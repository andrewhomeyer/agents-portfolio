/**
 * Shared IDV flow handlers invoked from both the Didit webhook and the
 * client-side status poll (`/api/idv/status`). These side-effects run AFTER
 * the session's idv_status / idv_co_status has been written to the DB.
 *
 * Three responsibilities:
 *  - Scenario B: first applicant of a joint pair hits `approved`
 *    → fire sendPartialCompleteConfirmation, stamp *_finished_notified_at
 *  - Decline counting: if the webhook reports `declined` and the count is a
 *    fresh failure for this applicant, increment the counter, fire a retry
 *    email (attempts 1-3) or intervention alert (attempt 4+)
 *  - No-ops for `review` or `pending` — CEO decision: treat as a hold, don't
 *    count as failure, don't email the client
 *
 * Design notes:
 *  - Idempotency: scenario B uses the stamp column as an on/off switch.
 *    Already-stamped → no duplicate email.
 *  - The intervention path sets `broker_intervention_needed_at` and fires the
 *    alert once; the reminder cron will then exclude this session.
 */
import type { SupabaseClient } from "@supabase/supabase-js";
import type { Broker, ClientSession, IdvStatus } from "@/types";
import {
  sendPartialCompleteConfirmation,
  sendIdvDeclinedRetryEmail,
  sendBrokerInterventionAlert,
} from "@/lib/email";
import { createDiditSession } from "@/lib/didit";
import { splitName } from "@/lib/idv-evidence";

const MAX_RETRY_ATTEMPTS = 3; // attempts 1-3 get retry email, attempt 4 triggers intervention

export type IdvFlowRole = "primary" | "co_applicant";

async function getTeamEmails(supabase: SupabaseClient, brokerId: string): Promise<string[]> {
  const { data } = await supabase
    .from("broker_team_members")
    .select("email")
    .eq("broker_id", brokerId);
  return (data || []).map((m: { email: string }) => m.email);
}

async function loadFullSession(
  supabase: SupabaseClient,
  sessionId: string
): Promise<(ClientSession & { brokers: Broker }) | null> {
  const { data } = await supabase
    .from("client_sessions")
    .select("*, brokers!client_sessions_broker_id_fkey(*)")
    .eq("id", sessionId)
    .single();
  return data as (ClientSession & { brokers: Broker }) | null;
}

/**
 * Scenario B: joint session, one applicant just got approved, partner not yet.
 * Fires a thank-you to the finisher, CCs broker+team, stamps the notified_at.
 * Safe to call multiple times — stamp column prevents duplicate sends.
 */
export async function handleIdvApprovedJoint(
  supabase: SupabaseClient,
  sessionId: string,
  approvedRole: IdvFlowRole
): Promise<{ fired: boolean }> {
  const session = await loadFullSession(supabase, sessionId);
  if (!session) return { fired: false };

  const isJoint = Boolean(session.co_applicant_name);
  if (!isJoint) return { fired: false };

  const primaryDone = session.idv_status === "approved";
  const coDone = session.idv_co_status === "approved";

  // Only fire for partial (one approved, the other not). If both are
  // approved the completion email path handles it.
  if (primaryDone && coDone) return { fired: false };
  if (!primaryDone && !coDone) return { fired: false };

  const stampField =
    approvedRole === "primary" ? "primary_finished_notified_at" : "co_finished_notified_at";
  const alreadyNotified =
    approvedRole === "primary"
      ? session.primary_finished_notified_at
      : session.co_finished_notified_at;
  if (alreadyNotified) return { fired: false };

  const broker = session.brokers;
  const finisherName = approvedRole === "primary" ? session.client_name : session.co_applicant_name || "";
  const finisherEmail = approvedRole === "primary" ? session.client_email : session.co_applicant_email || "";
  const partnerName = approvedRole === "primary" ? session.co_applicant_name || "" : session.client_name;

  if (!finisherEmail) return { fired: false };

  const teamEmails = await getTeamEmails(supabase, broker.id);
  const cc = [broker.email, ...teamEmails];

  try {
    await sendPartialCompleteConfirmation({
      broker,
      finisherName,
      finisherEmail,
      partnerName,
      cc,
    });
  } catch (err) {
    console.error(`sendPartialCompleteConfirmation failed for session ${sessionId}/${approvedRole}:`, err);
    // Still stamp the column to avoid infinite retries — we'd rather miss one
    // email than spam the client on every webhook retry.
  }

  await supabase
    .from("client_sessions")
    .update({ [stampField]: new Date().toISOString() })
    .eq("id", sessionId);

  return { fired: true };
}

/**
 * Decline handling: increment the applicant's failure count, then either
 * fire a retry email with a fresh Didit session (attempts 1-3) or an
 * intervention alert (attempt 4+).
 *
 * Callers must pass the CURRENT failure count (before increment) so this
 * function can compute the new count and decide the branch.
 */
export async function handleIdvDeclined(
  supabase: SupabaseClient,
  sessionId: string,
  declinedRole: IdvFlowRole,
  currentFailureCount: number
): Promise<{ branch: "retry" | "intervention" | "noop"; newCount: number }> {
  const session = await loadFullSession(supabase, sessionId);
  if (!session) return { branch: "noop", newCount: currentFailureCount };

  const broker = session.brokers;
  const newCount = (currentFailureCount || 0) + 1;

  const countField = declinedRole === "primary" ? "idv_failure_count" : "idv_co_failure_count";
  const clientName = declinedRole === "primary" ? session.client_name : session.co_applicant_name || "";
  const clientEmail = declinedRole === "primary" ? session.client_email : session.co_applicant_email || "";
  const token = declinedRole === "primary" ? session.unique_token : session.co_applicant_token || "";

  if (!clientEmail || !token) {
    // Nothing we can do — at least record the increment
    await supabase.from("client_sessions").update({ [countField]: newCount }).eq("id", sessionId);
    return { branch: "noop", newCount };
  }

  const teamEmails = await getTeamEmails(supabase, broker.id);
  const recipients = [broker.email, ...teamEmails];

  if (newCount > MAX_RETRY_ATTEMPTS) {
    // Intervention branch: stop auto-retrying, alert broker+team
    const appUrl = process.env.NEXT_PUBLIC_APP_URL || "http://localhost:3000";
    const sessionDashboardUrl = `${appUrl}/broker/dashboard/sessions/${sessionId}`;

    // Per-role intervention flag (Phase 3b) — escalating one applicant must
    // not lock the other out of auto-retry.
    const interventionField =
      declinedRole === "primary"
        ? "broker_intervention_needed_at"
        : "broker_co_intervention_needed_at";
    await supabase
      .from("client_sessions")
      .update({
        [countField]: newCount,
        [interventionField]: new Date().toISOString(),
      })
      .eq("id", sessionId);

    try {
      await sendBrokerInterventionAlert({
        broker,
        clientName,
        failureCount: newCount,
        sessionDashboardUrl,
        recipients,
      });
    } catch (err) {
      console.error(`sendBrokerInterventionAlert failed for session ${sessionId}:`, err);
    }

    return { branch: "intervention", newCount };
  }

  // Retry branch: generate a fresh Didit session and email a retry link
  const appUrl = process.env.NEXT_PUBLIC_APP_URL || "http://localhost:3000";
  const redirectUrl = `${appUrl}/c/${token}`;

  try {
    const diditSession = await createDiditSession({
      referenceId: `${sessionId}${declinedRole === "co_applicant" ? ":co" : ""}`,
      redirectUrl,
      email: clientEmail,
      expectedDetails: splitName(clientName),
    });

    const updates: Record<string, unknown> = { [countField]: newCount };
    if (declinedRole === "primary") {
      updates.idv_session_id = diditSession.session_id;
      updates.idv_status = "pending";
    } else {
      updates.idv_co_session_id = diditSession.session_id;
      updates.idv_co_status = "pending";
    }

    await supabase.from("client_sessions").update(updates).eq("id", sessionId);

    await sendIdvDeclinedRetryEmail({
      broker,
      clientName,
      clientEmail,
      retryLink: redirectUrl,
      cc: recipients,
    });
  } catch (err) {
    console.error(`Decline retry flow failed for session ${sessionId}/${declinedRole}:`, err);
    // At minimum, make sure the increment persisted
    await supabase.from("client_sessions").update({ [countField]: newCount }).eq("id", sessionId);
  }

  return { branch: "retry", newCount };
}

/** Lightweight helper: is this a non-decisive status we should ignore? */
export function isNoopStatus(status: IdvStatus | string | null): boolean {
  return status === "review" || status === "pending" || status == null;
}

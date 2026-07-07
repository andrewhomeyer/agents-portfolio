/**
 * Pure routing logic for the daily client reminder cron. Extracted so it can
 * be unit-tested without a Supabase connection or Resend client.
 *
 * Input: a session snapshot and the current timestamp.
 * Output: a list of reminder actions to fire, one per applicant that needs
 * nudging. An empty list means no reminders for this session today.
 *
 * Scenarios covered (v3 design):
 *   - Solo, nothing started → sendClientReminderEmail (no CC)
 *   - Solo, signed no IDV → sendSoloSignedNoIdvReminder (CC broker+team)
 *   - Joint, neither started → sendClientReminderEmail to each unfinished,
 *       CC broker+team
 *   - Joint, both signed but no IDV → sendJointBothSignedNoIdvReminder to
 *       each unfinished applicant, CC broker+team+partner
 *   - Joint, partner finished, this person not → sendJointWaitingReminder,
 *       CC broker+team+finished partner, but ONLY if 24h+ since partner's
 *       *_finished_notified_at (scenario C cooldown)
 *   - Any applicant IDV-approved → skip that applicant
 *   - broker_archived_at or broker_intervention_needed_at set → skip whole
 *       session (cron caller should filter these out before calling this)
 *
 * The 23h cooldown on last_reminder_at / last_co_reminder_at is checked per
 * applicant.
 */

export type ReminderTemplate =
  | "client_invite_reminder"
  | "solo_signed_no_idv"
  | "joint_both_signed_no_idv"
  | "joint_waiting";

export interface ReminderSessionState {
  id: string;
  status: string;
  client_name: string;
  client_email: string | null;
  co_applicant_name: string | null;
  co_applicant_email: string | null;
  unique_token: string;
  co_applicant_token: string | null;
  signature_data: string | null;
  co_signature_data: string | null;
  idv_status: string | null;
  idv_co_status: string | null;
  primary_finished_notified_at: string | null;
  co_finished_notified_at: string | null;
  last_reminder_at: string | null;
  last_co_reminder_at: string | null;
  broker_email: string;
  team_emails: string[];
}

export interface ReminderAction {
  role: "primary" | "co_applicant";
  template: ReminderTemplate;
  to_email: string;
  to_name: string;
  token: string;
  cc: string[];
  partner_name?: string;
}

const COOLDOWN_MS = 23 * 60 * 60 * 1000; // 23 hours
const PARTNER_WAIT_MS = 24 * 60 * 60 * 1000; // 24 hours after first partner finishes

function withinCooldown(lastAt: string | null, now: number): boolean {
  if (!lastAt) return false;
  return now - Date.parse(lastAt) < COOLDOWN_MS;
}

export function routeReminders(
  session: ReminderSessionState,
  now: number
): ReminderAction[] {
  const actions: ReminderAction[] = [];
  const isJoint = Boolean(session.co_applicant_name && session.co_applicant_email);

  const primaryApproved = session.idv_status === "approved";
  const coApproved = session.idv_co_status === "approved";
  const primarySigned = Boolean(session.signature_data);
  const coSigned = Boolean(session.co_signature_data);

  const primaryInCooldown = withinCooldown(session.last_reminder_at, now);
  const coInCooldown = withinCooldown(session.last_co_reminder_at, now);

  // Solo path
  if (!isJoint) {
    if (primaryApproved) return actions; // done
    if (primaryInCooldown) return actions;
    if (!session.client_email) return actions;

    if (primarySigned) {
      // Solo, signed but no IDV → solo_signed_no_idv, CC broker+team
      actions.push({
        role: "primary",
        template: "solo_signed_no_idv",
        to_email: session.client_email,
        to_name: session.client_name,
        token: session.unique_token,
        cc: [session.broker_email, ...session.team_emails],
      });
    } else {
      // Solo, nothing yet → plain invite reminder, no CC
      actions.push({
        role: "primary",
        template: "client_invite_reminder",
        to_email: session.client_email,
        to_name: session.client_name,
        token: session.unique_token,
        cc: [],
      });
    }
    return actions;
  }

  // Joint path — handle each side independently
  const primaryFinished = primaryApproved;
  const coFinished = coApproved;

  // Both approved: nothing to do (completion email already fired)
  if (primaryFinished && coFinished) return actions;

  // Joint waiting scenario: one IDV done, the other hasn't.
  // Previously gated by a 24h "partner finished" notification stamp, but
  // the 2026-04-20 signature-gate change retired the partial-complete
  // email that used to set that stamp. The 23h last_reminder_at cooldown
  // already prevents nudge-spam.
  if (primaryFinished && !coFinished) {
    if (!coInCooldown && session.co_applicant_email && session.co_applicant_token) {
      actions.push({
        role: "co_applicant",
        template: "joint_waiting",
        to_email: session.co_applicant_email,
        to_name: session.co_applicant_name || "",
        token: session.co_applicant_token,
        cc: [session.broker_email, ...session.team_emails, session.client_email || ""].filter(Boolean),
        partner_name: session.client_name,
      });
    }
    return actions;
  }
  if (coFinished && !primaryFinished) {
    if (!primaryInCooldown && session.client_email) {
      actions.push({
        role: "primary",
        template: "joint_waiting",
        to_email: session.client_email,
        to_name: session.client_name,
        token: session.unique_token,
        cc: [session.broker_email, ...session.team_emails, session.co_applicant_email || ""].filter(Boolean),
        partner_name: session.co_applicant_name || "",
      });
    }
    return actions;
  }

  // Neither approved. Two sub-cases.
  const bothSigned = primarySigned && coSigned;

  if (bothSigned) {
    // Both signed, neither approved → both get joint_both_signed_no_idv
    if (!primaryInCooldown && session.client_email) {
      actions.push({
        role: "primary",
        template: "joint_both_signed_no_idv",
        to_email: session.client_email,
        to_name: session.client_name,
        token: session.unique_token,
        cc: [session.broker_email, ...session.team_emails, session.co_applicant_email || ""].filter(Boolean),
        partner_name: session.co_applicant_name || "",
      });
    }
    if (!coInCooldown && session.co_applicant_email && session.co_applicant_token) {
      actions.push({
        role: "co_applicant",
        template: "joint_both_signed_no_idv",
        to_email: session.co_applicant_email,
        to_name: session.co_applicant_name || "",
        token: session.co_applicant_token,
        cc: [session.broker_email, ...session.team_emails, session.client_email || ""].filter(Boolean),
        partner_name: session.client_name,
      });
    }
    return actions;
  }

  // Joint, pre-signature state — nudge each unfinished party with standard invite.
  // "Unfinished" = not IDV-approved (which for pre-signature obviously means
  // hasn't signed yet either). CC broker+team on joint.
  const cc = [session.broker_email, ...session.team_emails];
  if (!primaryFinished && !primaryInCooldown && session.client_email) {
    actions.push({
      role: "primary",
      template: "client_invite_reminder",
      to_email: session.client_email,
      to_name: session.client_name,
      token: session.unique_token,
      cc,
    });
  }
  if (!coFinished && !coInCooldown && session.co_applicant_email && session.co_applicant_token) {
    actions.push({
      role: "co_applicant",
      template: "client_invite_reminder",
      to_email: session.co_applicant_email,
      to_name: session.co_applicant_name || "",
      token: session.co_applicant_token,
      cc,
    });
  }

  return actions;
}

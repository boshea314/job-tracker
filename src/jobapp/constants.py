"""Exact dropdown values from the Google Sheet."""

STATUSES = [
    "Have Not Applied",
    "Submitted - Pending Response",
    "Rejected",
    "Interviewing",
    "Offer Extended - In Progress",
    "Job Rec Removed/Deactivated",
    "Ghosted",
    "Offer Extended - Did Not Accept",
    "Re-Applied With Updated Resume",
    "Rescinded Application (Self) / Decided not a good fit",
    "Not For Me",
    "Sent Follow Up Email",
    "N/A",
]

REJECTION_REASONS = [
    "Filled - Internal",
    'Generic "Not A Good Fit"',
    "No New Applicants",
    "Eliminated Role",
    "Changed Job Scope",
    "Applied Too Late",
    "Auto-Reject: No Feedback Provided",
    "1st Round Rejection - Feedback Provided",
    "1st Round Rejection - No Feedback Provided",
    "Middle Round Rejection - Feedback Provided",
    "Middle Round Rejection - No Feedback Provided",
    "N/A",
    "Final Round Rejection - Feedback Provided",
    "Final Round Rejection - No Feedback Provided",
    "No Response: Sent Email",
    "Post-Interview Follow-Up Email",
]

QUEUE_STATUSES = [
    "To do", "Filled - review tab", "Needs you", "Submitted", "Logged in tracker", "Skipped",
]

# The sheet's first header is literally "Column 1"; it holds the company.
TRACKER_HEADER = [
    "Column 1", "Application Status", "Role", "Low Salary", "High Salary",
    "Date Submitted", "Link to Job Req", "Rejection Reason", "Notes/Contact",
]

# Groups used by the dashboard. Every name must be in STATUSES or REJECTION_REASONS.
# "Response" per the spec: Ghosted and Submitted - Pending Response are not responses.
RESPONSE_STATUSES = {
    "Rejected", "Interviewing", "Offer Extended - In Progress", "Offer Extended - Did Not Accept",
}
# Rows that never became an application.
NOT_APPLIED_STATUSES = {"Have Not Applied", "Not For Me", "N/A"}
AWAITING_STATUSES = {
    "Submitted - Pending Response", "Sent Follow Up Email", "Re-Applied With Updated Resume",
}
INTERVIEW_STATUSES = {
    "Interviewing", "Offer Extended - In Progress", "Offer Extended - Did Not Accept",
}
# Rejection reasons that mean there was an interview first.
INTERVIEW_REASONS = {r for r in REJECTION_REASONS
                     if r.split(" Round")[0] in {"1st", "Middle", "Final"}} | {
    "Post-Interview Follow-Up Email"}
PAY_PERIODS = ["year", "hour"]

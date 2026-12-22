"""Colors copied from the Google Sheet's "Job Applications" table, read once on 2026-12-22.

Each dropdown value maps to (background, text). "Auto-Reject: No Feedback Provided" has no
color in the sheet, so it is left out and shows unstyled.
"""

STATUS_COLORS: dict[str, tuple[str, str]] = {
    "Have Not Applied": ("#C6DBE1", "#215A6C"),
    "Submitted - Pending Response": ("#FFE5A0", "#473821"),
    "Rejected": ("#B10202", "#FFCFC9"),
    "Interviewing": ("#D4EDBC", "#11734B"),
    "Offer Extended - In Progress": ("#FFC8AA", "#753800"),
    "Job Rec Removed/Deactivated": ("#5A3286", "#E5CFF2"),
    "Ghosted": ("#0A53A8", "#BFE0F6"),
    "Offer Extended - Did Not Accept": ("#215A6C", "#C6DBE1"),
    "Re-Applied With Updated Resume": ("#90BCFF", "#000000"),
    "Rescinded Application (Self) / Decided not a good fit": ("#F7955A", "#000000"),
    "Not For Me": ("#E6CFF2", "#5A3286"),
    "Sent Follow Up Email": ("#11734B", "#D4EDBC"),
    "N/A": ("#3D3D3D", "#E5E5E5"),
}

REJECTION_COLORS: dict[str, tuple[str, str]] = {
    "Filled - Internal": ("#E6CFF2", "#5A3286"),
    'Generic "Not A Good Fit"': ("#C6DBE1", "#215A6C"),
    "No New Applicants": ("#753800", "#FFC8AA"),
    "Eliminated Role": ("#B10202", "#FFCFC9"),
    "Changed Job Scope": ("#FFC8AA", "#753800"),
    "Applied Too Late": ("#FFE5A0", "#473821"),
    "1st Round Rejection - Feedback Provided": ("#C6DBE1", "#215A6C"),
    "1st Round Rejection - No Feedback Provided": ("#215A6C", "#C6DBE1"),
    "Middle Round Rejection - Feedback Provided": ("#5A3286", "#E5CFF2"),
    "Middle Round Rejection - No Feedback Provided": ("#FFC8AA", "#753800"),
    "N/A": ("#3D3D3D", "#E5E5E5"),
    "Final Round Rejection - Feedback Provided": ("#215A6C", "#C6DBE1"),
    "Final Round Rejection - No Feedback Provided": ("#FFCFC9", "#B10202"),
    "No Response: Sent Email": ("#074151", "#FFFFFF"),
    "Post-Interview Follow-Up Email": ("#EC1A1A", "#FAFAFA"),
}

# Table styling
HEADER_BG = "#356854"
BAND_BG = ("#FFFFFF", "#F6F8F9")

# The sheet's 35-day rule: light red background, bold text.
AGE_HIGHLIGHT = ("#F4CCCC", "bold")
AGE_DAYS = 35

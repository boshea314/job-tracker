"""Which answer goes in which field. Made-up profile only."""

from jobapp.forms.answers import (BLANK, FILL, FLAG, LETTER, RESUME, Field, Job, answer_for,
                                  desired_salary, posted_range)

PROFILE = {
    "name": {"first": "Alex", "last": "Example"}, "email": "alex@example.com",
    "phone": "555-0100", "linkedin": "https://linkedin.example/alex", "city": "Springfield",
    "country": "United States", "current": {"company": "Northwind Media", "title": "Analyst"},
    "work_authorized_us": True, "needs_sponsorship": False, "relocate": None,
    "self_identification": {"gender": "Female"},
}
JOB = Job("Example Health", "Data Analyst", "https://job-boards.greenhouse.io/example/jobs/1",
          "Pay: $100,000 - $140,000 a year.")


def ans(label, kind="text", options=(), required=False, profile=PROFILE, job=JOB):
    return answer_for(Field("k", kind, label, required, list(options)), profile, job)


def test_profile_fields():
    assert ans("First Name*").value == "Alex"
    assert ans("Last Name*").value == "Example"
    assert ans("Full name ✱").value == "Alex Example"
    assert ans("Email").value == "alex@example.com"
    assert ans("Location (City)*").value == "Springfield"
    assert ans("Current company").value == "Northwind Media"
    assert ans("LinkedIn Profile*").source == "profile: LinkedIn"


def test_yes_no_uses_the_options():
    a = ans("Are you legally authorized to work in the United States?", "select", ["Yes", "No"])
    assert (a.action, a.value) == (FILL, "Yes")
    a = ans("Will you require visa sponsorship?", "radio", ["Yes, I will", "No, I won't"])
    assert a.value == "No, I won't"
    a = ans("Will you now or in the future require visa sponsorship?", "combobox",
            ["Requires sponsorship for employment authorization", "Does not require sponsorship"])
    assert a.value == "Does not require sponsorship"
    a = ans("Do you need sponsorship?", "select", ["Sometimes", "Maybe later", "Unsure"])
    assert a.action == FLAG   # not clear-cut: never guessed
    a = ans("Are you willing to relocate?", "select", ["Yes", "No"], required=True)
    assert a.action == FLAG  # not in the profile: never guessed


def test_salary_rule_is_40_percent():
    assert desired_salary("$100,000 - $140,000") == "$116,000"
    assert desired_salary("$45 - $60/hr") == "$51 per hour"
    assert posted_range("no pay listed") is None
    assert ans("What are your compensation expectations?").value == "$116,000"
    no_range = Job("Example Health", "Analyst", None, "")
    assert ans("Desired salary", job=no_range).action == FLAG


def test_always_left_for_the_user():
    for label in ("How many years of SQL experience do you have?", "Why do you want to work here?",
                  "Were you referred by an employee?", "Please list two references",
                  "What is your GPA?", "I acknowledge the privacy notice",
                  "Have you previously worked for Example Health?",
                  "Do you have any conflicts of interest?"):
        assert ans(label, required=True).action == FLAG, label
    assert ans("I agree to receive text messages", "checkbox").action == BLANK
    assert ans("I agree to the terms", "checkbox", required=True).action == FLAG


def test_self_identification_saved_then_decline():
    assert ans("Gender", "select", ["Male", "Female", "Decline"]).value == "Female"
    a = ans("Veteran status", "select", ["I am a veteran", "I am not a veteran",
                                         "I don't wish to answer"])
    assert (a.value, a.source) == ("I don't wish to answer", "rule: decline when no saved answer")
    assert ans("Disability status", "select", ["Yes", "No"]).action == FLAG


def test_files_and_letters():
    assert ans("Resume/CV*", "file").action == RESUME
    assert ans("Cover Letter", "file").action == LETTER
    assert ans("Cover letter", "textarea").action == LETTER
    assert ans("Writing sample", "file", required=True).action == FLAG


def test_how_did_you_hear():
    a = ans("How did you hear about us?", "select", ["LinkedIn", "Company website", "Other"])
    assert a.value == "Company website"
    linkedin = Job("Example", "Analyst", "https://www.linkedin.com/jobs/view/1")
    assert ans("How did you hear about us?", "select", ["LinkedIn", "Other"],
               job=linkedin).value == "LinkedIn"


def test_unknown_required_is_flagged_unknown_optional_blank():
    assert ans("Favourite colour", required=True).action == FLAG
    assert ans("Favourite colour").action == BLANK
    assert ans("Country", "combobox", required=True, profile={}).action == FLAG


def test_wrong_matches_fixed():
    # "major life activities" is about disability, not a field of study
    a = ans("Do you have a disability that substantially limits one or more of your major "
            "life activities?", "select", ["Yes", "No", "I don't wish to answer"])
    assert a.value == "I don't wish to answer"
    # an education start date is not the notice period
    assert ans("Start date month", "combobox", options=["January"]).action == BLANK
    assert ans("What is your earliest start date?").source == "profile: notice"


def test_state_uses_full_name_in_lists():
    profile = PROFILE | {"mailing_address": {"state": "NY"}}
    assert ans("Region (State/Province)", "combobox", profile=profile).value == "New York"
    assert ans("State", "text", profile=profile).value == "NY"


def test_salary_prefers_the_tracker_range():
    from decimal import Decimal
    job = Job("Example", "Analyst", None, "Pay: $50,000 - $60,000",
              salary_low=Decimal("126000"), salary_high=Decimal("154000"))
    a = ans("Desired salary", job=job)
    assert (a.value, a.source) == ("$137,000", "rule: 40% up the tracker's salary range")
    assert ans("Desired salary", "number", job=job).value == "137000"


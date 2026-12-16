import httpx
import respx

from bdagent.models import Business, Contact, Evidence
from bdagent.settings import Settings
from bdagent.verify import linkedin_ok, normalise_text, person_confidence, quote_supported

MCA = "https://www.zaubacorp.com/company/FIXIT/U1"
LI = "https://in.linkedin.com/in/ravik"
SITE = "https://fixit.in/"


def test_normalise_text_strips_honorifics_and_punctuation():
    assert normalise_text("  Sh. Ramesh   JI, Owner! ") == "ramesh owner"


def test_quote_with_different_spacing_and_case_is_supported():
    assert quote_supported("Team of 12  TECHNICIANS", "Our team of 12 technicians works daily.")


def test_invented_quote_is_not_supported():
    assert not quote_supported("founded by Arjun Mehta in 1998", "Fixit repairs phones in Ameerpet since 2010.")


def test_honorific_name_matches_plain_page():
    assert quote_supported("Sh. Ramesh Ji", "Ramesh, Proprietor")


def test_latin_quote_does_not_match_devanagari_page():
    assert not quote_supported("Ramesh Kumar, Proprietor", "रमेश कुमार, प्रोपराइटर")


def test_empty_quote_or_page_is_not_supported():
    assert not quote_supported("", "anything")
    assert not quote_supported("Ravi", "")


def test_person_confidence_by_source_type():
    assert person_confidence("Ravi", [MCA, LI]) == "verified"
    assert person_confidence("Ravi", [LI]) == "single_source"
    assert person_confidence("Ravi", [LI, "https://www.linkedin.com/in/other"]) == "single_source"
    assert person_confidence("Ravi", []) == "dropped"


@respx.mock
def test_linkedin_ok_cases(store):
    respx.get("https://in.linkedin.com/in/gone").mock(return_value=httpx.Response(404))
    respx.get(LI).mock(return_value=httpx.Response(999))
    store.cache_page(LI, "Ravi Kumar - Founder - Fixit | LinkedIn")
    with httpx.Client() as c:
        assert linkedin_ok(LI, "Ravi Kumar", c, store)
        assert not linkedin_ok("https://in.linkedin.com/in/gone", "Ravi Kumar", c, store)
        assert not linkedin_ok(LI, "Someone Else", c, store)


def _biz(store, run, **kw):
    b = Business(id=kw.pop("id", "b1"), run_id=run.id, name="Fixit", city="Hyderabad", website=SITE,
                 stage_done=["discover", "enrich", "contacts"], **kw)
    store.upsert_business(b)
    return b



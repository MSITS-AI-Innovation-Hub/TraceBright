from core.search import KeywordSearcher, words


def test_keyword_search_finds_the_right_section(section):
    other = section.model_copy(update={"section_id": "361.41", "citation": "34 CFR 361.41",
                                       "heading": "Processing referrals and applications",
                                       "text": "An eligibility determination must be made within 60 days."})
    searcher = KeywordSearcher([section, other])
    hits = searcher.search("how many days to determine eligibility")
    assert hits[0].section_ref == "34-cfr-361#361.41"
    assert "60 days" in hits[0].snippet


def test_filters_and_no_match(section):
    searcher = KeywordSearcher([section])
    assert searcher.search("record of services", jurisdiction="mississippi") == []
    assert searcher.search("zebra") == []


def test_words_keep_section_numbers():
    assert "361.47" in words("See 34 CFR 361.47 for records")

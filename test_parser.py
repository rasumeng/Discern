
from parse_usfm import parse_matthew

verses = parse_matthew()

def get_verse(chapter, number):
    for verse in verses:
        if verse["chapter"] == chapter and verse["verse"] == number:
            return verse["clean_text"]

    return None


# Test 1: Expected number of parsed records
assert len(verses) == 1071

# Test 2: Known Scripture text
assert get_verse(1, 1) == (
    "The book of the genealogy of Jesus Christ, "
    "the son of David, the son of Abraham."
)

# Test 3: Multiline verse content
assert "God with us" in get_verse(1, 23)

# Test 4: Beatitudes
assert "peacemakers" in get_verse(5, 9)

print("All parser tests passed!")

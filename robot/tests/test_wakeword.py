import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from wakeword import WakeMatcher, strip_marks


class Strip(unittest.TestCase):
    def test_marks(self):
        self.assertEqual(strip_marks("Đến"), "den")
        self.assertEqual(strip_marks("Mì"), "mi")
        self.assertEqual(strip_marks("Nhắc!"), "nhac")


class Matching(unittest.TestCase):
    # "Mi Ni" is a stand-in used only by these tests, not the project's wake word.
    def setUp(self):
        self.m = WakeMatcher("Mi Ni", strict=False)

    def test_basic_with_particle_and_request(self):
        r = self.m.find("Mi Ni ơi, nhắc tôi uống thuốc")
        self.assertEqual(r.remainder, "nhắc tôi uống thuốc")

    def test_tones_are_ignored(self):
        self.assertIsNotNone(self.m.find("mì nị"))
        self.assertIsNotNone(self.m.find("MI NI"))

    def test_alone(self):
        self.assertEqual(self.m.find("mi ni").remainder, "")

    def test_inside_a_sentence(self):
        self.assertEqual(self.m.find("à này mi ni giờ là mấy giờ").remainder, "giờ là mấy giờ")

    def test_other_words_do_not_match(self):
        for t in ("hôm nay trời đẹp", "mi li ơi", "ni mi", "mi", "", "mì tôm ni"):
            self.assertIsNone(self.m.find(t), t)

    def test_one_recognizer_slip_in_a_long_word(self):
        m = WakeMatcher("Hoa Mai Vàng")
        self.assertIsNotNone(m.find("hoa mai vang"))
        self.assertIsNotNone(m.find("hoa mai vanh"))    # one letter off in a 4-letter word
        self.assertIsNone(m.find("hoa mai van"))        # a different 3-letter word

    def test_short_words_need_an_exact_match(self):
        self.assertIsNone(WakeMatcher("Bi Bo").find("bi bu"))


class Strict(unittest.TestCase):
    """The project's activation phrase: 'bá khí' (two everyday syllables, so it must be said on its own)."""
    def setUp(self):
        self.m = WakeMatcher("bá khí")

    def test_strict_is_on_by_default_for_short_words_only(self):
        self.assertTrue(self.m.strict)
        self.assertFalse(WakeMatcher("Hoa Mai Vàng").strict)

    def test_accepted_forms(self):
        for t in ("Bá khí", "bá khí.", "Bá khí!", "bá khí ạ", "bá khí nhé", "bà khí", "ba khi", "bả khí"):
            # tone slips by the recognizer still match
            self.assertIsNotNone(self.m.find(t), t)

    def test_it_is_a_trigger_so_there_is_never_a_command_attached(self):
        self.assertEqual(self.m.find("Bá khí").remainder, "")

    def test_ordinary_sentences_do_not_wake_it(self):
        for t in ("ba khi nào về", "bà khi ấy còn trẻ", "con nhớ ba khi đi chợ", "hôm nay trời đẹp",
                  "bá khí nhắc tôi uống thuốc", "bá khí ơi, nhắc tôi", "này bá khí",
                  "ba khi nào về, bá khí"):                    # command attached or phrase inside a sentence
            self.assertIsNone(self.m.find(t), t)


class Aliases(unittest.TestCase):
    def test_a_known_misspelling_activates_only_on_its_own(self):
        m = WakeMatcher("bá khí", aliases=["quá khí", "có khiến"])
        self.assertIsNotNone(m.find("QUÁ KHÍ"))
        self.assertIsNotNone(m.find("có khiến"))
        self.assertIsNone(m.find("có khiến tôi buồn"))        # inside a sentence: still ignored
        self.assertIsNone(m.find("quá khí hậu nóng"))

    def test_no_aliases_by_default(self):
        self.assertIsNone(WakeMatcher("bá khí").find("quá khí"))


class Rejections(unittest.TestCase):
    def test_common_or_short_words_are_refused(self):
        for w in ("", "ơi", "bạn ơi", "Xin chào", "Bi", "Ông ơi"):
            with self.assertRaises(ValueError, msg=w):
                WakeMatcher(w)

    def test_good_words_are_accepted(self):
        for w in ("Mi Ni", "Hoa Mai Vàng", "Robot Minh"):
            WakeMatcher(w)


if __name__ == "__main__":
    unittest.main()

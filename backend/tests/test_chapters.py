"""Chapter detection on a textbook laid out as titled pieces with author lines."""
import unittest

from processing.chunker import detect_chapters
from processing.pdf_extractor import Page

FILLER = "આ પાઠમાં વિદ્યાર્થીઓ ભાષા અને મૂલ્યો વિશે શીખે છે. સ્વાધ્યાય અને પ્રવૃત્તિઓ આપેલી છે."


def page(n, *lines):
    return Page(n, "\n".join(lines + (FILLER,)), "ocr")


def book(contents=None):
    pages = [
        # Epigraph page: several verses, each with its poet. Not a chapter.
        page(1, "રમતાં રમતાં લડી પડે ભે માણસ છે !", "હસતાં હસતાં રડી પડે ભે માણસ છે !",
             "- જયંત પાઠક", "હુંય ગની નીકળ્યો છું", "- ગની દહીંવાળા"),
        page(2, *(contents or ["પ્રસ્તાવના"])),
        page(3, "આ તો ઈશ તણો આવાસ", "- કરસનદાસ માણેક",
             "કરસનદાસ માણેકનો જન્મ કરાંચીમાં થયો હતો."),
        page(4, "1. વાતચીત.", "2. ઉદાહરણ વાંચો."),  # exercises: not a chapter
        page(5, "સાઈકલ-સવારીની ખાટીમીઠી", "- મનસુખ સલ્લા",
             "મનસુખ સલ્લાનો જન્મ થયો હતો."),
        # Dialogue lines that start with a dash: not author lines.
        page(6, ". રવીન્દ્ર ગયો ખરો.", "- મારી પાસે છત્રી નહોતી તેથી હું પલળી ગયો.",
             "- એ ઘરે આવ્યો."),
        # Title lost to OCR: only the author line and biography remain.
        page(7, "- ફાધર વાલેસ", "ફાધર વાલેસનો જન્મ સ્પેન દેશમાં થયો હતો."),
        page(8, "ગઢની રઢ છોડો !", "- ભાનુકુમાર ત્રિવેદી",
             "ભાનુકુમાર ત્રિવેદીનો જન્મ થયો હતો."),
    ]
    return pages


class AnthologyChapters(unittest.TestCase):
    def test_pieces_open_at_title_and_author_line(self):
        chapters = detect_chapters(book())
        self.assertEqual([(c.start_page, c.end_page) for c in chapters],
                         [(3, 4), (5, 6), (7, 7), (8, 8)])
        self.assertEqual(chapters[0].title, "આ તો ઈશ તણો આવાસ")
        self.assertEqual(chapters[1].title, "સાઈકલ-સવારીની ખાટીમીઠી")

    def test_missing_title_falls_back_to_author(self):
        self.assertEqual(detect_chapters(book())[2].title, "ફાધર વાલેસ")

    def test_contents_page_names_and_adds_pieces(self):
        # Printed page = PDF page - 2. Two titles agree, so the offset is trusted.
        contents = ["અનુક્રમણિકા", "આ તો ઈશ તણો આવાસ 1", "સાઈકલ-સવારીની ખાટીમીઠી 3",
                    "ખોટો જવાબ 5", "ગઢની રઢ છોડો ! 6"]
        chapters = detect_chapters(book(contents))
        self.assertEqual(chapters[2].title, "ખોટો જવાબ")
        self.assertEqual(len(chapters), 4)

    def test_excerpt_with_one_piece_uses_it(self):
        excerpt = [page(1, "- યશવંત મહેતા", "યશવંત મહેતાનો જન્મ લીલાપુરમાં થયો હતો."),
                   page(2, "4 a હિ \"", "ટેબલની સામે એક બારણું હતું.")]
        chapters = detect_chapters(excerpt)
        self.assertEqual([(c.start_page, c.end_page, c.title) for c in chapters],
                         [(1, 2, "યશવંત મહેતા")])

    def test_ocr_noise_is_not_a_numbered_heading(self):
        self.assertEqual(detect_chapters([page(1, "4 a હિ \""), page(2, "7 ; ૩ |")]), [])

    def test_contents_without_agreement_is_ignored(self):
        contents = ["અનુક્રમણિકા", "આ તો ઈશ તણો આવાસ 1", "ખોટો જવાબ 5"]
        self.assertEqual(detect_chapters(book(contents))[2].title, "ફાધર વાલેસ")


if __name__ == "__main__":
    unittest.main()


PROSE = ("છમાસિક પરીક્ષા ગયા પછી એક દિવસ શાળાના શિક્ષકભાઈઓની સાથે હું બેઠો હતો. "
         "મેં વાંચ્યું વિચાર્યું તો ઘણું હતું પરંતુ મને અનુભવ ન હતો.")


def prose_page(n, *lines):
    return Page(n, "\n".join(lines + (PROSE,)), "digital")


class OrdinalHeadings(unittest.TestCase):
    """Divasvapna opens its parts with "પ્રથમ ખંડ" and the title on the next line."""

    def test_ordinal_part_headings_with_title_on_the_next_line(self):
        # Each part runs several pages: a "chapter" every page or two would be
        # rejected as heading noise, as it should be.
        openers = {2: ("પ્રથમ ખંડ", "પ્રયોગની શરૂઆત", ": ૧ :"),
                   6: ("દ્વિતીય ખંડ", "પ્રયોગની પ્રગતિ", ": ૧ :"),
                   10: ("તૃતીય ખંડ", "છ માસને અંતે"),
                   14: ("ચતુર્થ ખંડ", "છેલ્લો મેળાવડો", ": ૧ :")}
        pages = [prose_page(1, "નિવેદન")] + [prose_page(n, *openers.get(n, (": ૨ :",)))
                                             for n in range(2, 18)]
        chapters = detect_chapters(pages)
        self.assertEqual([(c.title, c.start_page, c.end_page) for c in chapters], [
            ("પ્રથમ ખંડ: પ્રયોગની શરૂઆત", 2, 5),
            ("દ્વિતીય ખંડ: પ્રયોગની પ્રગતિ", 6, 9),
            ("તૃતીય ખંડ: છ માસને અંતે", 10, 13),
            ("ચતુર્થ ખંડ: છેલ્લો મેળાવડો", 14, 17),
        ])

    def test_everyday_ordinals_and_a_title_on_the_same_line(self):
        pages = ([prose_page(1, "પહેલો ભાગ : ગામ")] + [prose_page(n) for n in range(2, 5)]
                 + [prose_page(5, "બીજો ભાગ : શહેર")] + [prose_page(n) for n in range(6, 9)])
        self.assertEqual([c.title for c in detect_chapters(pages)],
                         ["પહેલો ભાગ: ગામ", "બીજો ભાગ: શહેર"])

    def test_a_sentence_that_mentions_a_part_is_not_a_heading(self):
        pages = [prose_page(1, "પ્રથમ ખંડમાં આપણે જોયું તેમ શિક્ષક પ્રયોગ શરૂ કરે છે."),
                 prose_page(2, "બીજા ભાગમાં વાર્તા આગળ વધે છે.")]
        self.assertEqual(detect_chapters(pages), [])

    def test_section_markers_inside_a_part_are_not_chapters(self):
        pages = [prose_page(1, "પ્રથમ ખંડ", "પ્રયોગની શરૂઆત", ": ૧ :"),
                 prose_page(2, ": ૨ :"), prose_page(3, ": ૩ :")]
        self.assertEqual([(c.start_page, c.end_page) for c in detect_chapters(pages)], [(1, 3)])

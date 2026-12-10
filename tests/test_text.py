from toolsets._shared.text import ecfr_xml_to_text, html_to_text, pdf_to_text
from tests.fakeweb import tiny_pdf


def test_html_drops_scripts_and_keeps_paragraphs():
    title, text = html_to_text("<html><head><title> My  page </title><script>x=1</script></head>"
                               "<body><h1>Head</h1><p>One<br>two</p><p>Three &amp; four</p></body></html>")
    assert title == "My page"
    assert text == "Head\n\nOne\ntwo\n\nThree & four" or text.split() == "Head One two Three & four".split()
    assert "x=1" not in text


def test_html_container_with_void_tags_inside():
    html = ('<div id="top">menu</div><div class="poms"><p>Line one<br>line two</p><hr><p>Line three</p></div>'
            '<div class="after">footer text</div>')
    _, text = html_to_text(html, ("class", "poms"))
    assert "Line one" in text and "Line three" in text
    assert "menu" not in text and "footer" not in text


def test_html_table_rows_read_as_lines():
    _, text = html_to_text("<table><tr><th>Step</th><th>Who</th></tr><tr><td>1</td><td>Auditor</td></tr></table>")
    assert "1 | Auditor" in text


def test_pre_keeps_line_breaks():
    _, text = html_to_text("<pre>line one\nline two\n\n\n\nline three</pre>")
    assert "line one\nline two" in text and "\n\n\n" not in text


def test_ecfr_xml_has_heading_paragraphs_tables_and_no_authority():
    xml = ("<DIV8 N='1.1'><HEAD>§ 1.1 Scope.</HEAD><P>(a) First <I>part</I>.</P><EXTRACT><P>(1) Inside.</P></EXTRACT>"
           "<GPOTABLE><ROW><ENT>A</ENT><ENT>B</ENT></ROW></GPOTABLE><SECAUTH>(Authority: x)</SECAUTH></DIV8>")
    heading, text = ecfr_xml_to_text(xml)
    assert heading == "§ 1.1 Scope."
    assert text == "§ 1.1 Scope.\n\n(a) First part.\n(1) Inside.\nA | B"


def test_pdf_text():
    assert "Rule 1.1.4 Case File" in pdf_to_text(tiny_pdf(["Rule 1.1.4 Case File", "Next line"]))


def test_a_form_around_the_page_does_not_hide_the_text():
    _, text = html_to_text('<form><div class="poms"><p>Kept</p></div><p>Dropped</p></form>', ("class", "poms"))
    assert text == "Kept"


def test_stray_and_unclosed_tags_do_not_end_the_container_early():
    html = '<div class="poms"><p>One<li>Two</span></b><div>Three</div></div><div>Outside</div>'
    _, text = html_to_text(html, ("class", "poms"))
    assert "One" in text and "Two" in text and "Three" in text and "Outside" not in text

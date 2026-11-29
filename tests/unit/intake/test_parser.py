from kg.intake.infrastructure.parser import _paragraphs, parse

DOC = "01900000-0000-7000-8000-0000000000d1"


def test_wrapped_pdf_lines_rejoin_into_one_sentence():
    text = "a) Học phần bắt buộc là học phần chứa đựng những nội dung kiến thức chính yếu của mỗi \nchương trình đào tạo. \nb) Học phần tự chọn."
    assert _paragraphs(text, blank_line_breaks=False) == [
        "a) Học phần bắt buộc là học phần chứa đựng những nội dung kiến thức chính yếu của mỗi chương trình đào tạo.",
        "b) Học phần tự chọn.",
    ]


def test_table_rows_stay_together_across_a_page_break():
    text = ("bao gồm: \nXếp loại Thang điểm 100 Điểm chữ Thang điểm 4 \nXuất sắc Từ 90 đến 100 A+ 4,0 \n"
            "11\n \nGiỏi Từ 80 đến cận 90 A 3,5 \nKém \nTừ 30 đến cận 40 D 1,0 \nd) Trường hợp khác.")
    assert _paragraphs(text, blank_line_breaks=False) == [
        "bao gồm:",
        "Xếp loại Thang điểm 100 Điểm chữ Thang điểm 4; Xuất sắc Từ 90 đến 100 A+ 4,0; "
        "Giỏi Từ 80 đến cận 90 A 3,5; Kém Từ 30 đến cận 40 D 1,0",
        "d) Trường hợp khác.",
    ]


def test_markdown_lines_and_blank_lines_still_split():
    ps = parse(DOC, "# Title\nThe login timeout is 5 s.\n\nSessions expire daily. They end at logout.".encode())
    assert [p.text for p in ps] == ["# Title", "The login timeout is 5 s.", "Sessions expire daily.", "They end at logout."]


def test_a_repeated_sentence_is_kept_each_time_with_its_own_stable_id():
    doc = "6f1c1d1e-0000-4000-8000-000000000000"
    text = b"Item ratings:\n\nLevel A | Score: 90 to 100\n\nYearly ratings:\n\nLevel A | Score: 90 to 100\n"
    ps = parse(doc, text)
    rows = [p for p in ps if p.text == "Level A | Score: 90 to 100"]
    assert len(rows) == 2 and rows[0].id != rows[1].id  # the second table is not lost
    assert [p.text for p in ps].index("Yearly ratings:") < rows[1].position  # each under its own heading
    assert [p.id for p in parse(doc, text)] == [p.id for p in ps]  # same text, same ids

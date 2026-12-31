"""The column names of the HNX tables in English. HNX names its columns in Vietnamese and data/staging/ keeps them as
served; every step translates a staging table right after reading it (in_english), so later tables and all rules use the
English names only. Cell values (company names, titles, status texts such as "Hết hiệu lực") are never translated.
Two HNX names may share one English name when they mean the same thing in different tables."""

ENGLISH = {
    # every table
    "STT": "row_no", "Tình trạng": "status", "Ghi chú": "note", "Ngày đăng tin": "posted_date",
    "Tài liệu đính kèm": "attachment", "Văn bản đính kèm": "attachment",
    # the bond and its terms
    "Mã TP": "bond_code", "Mã TP được chuyển đổi": "bond_code", "Doanh nghiệp": "issuer", "Tên DN": "issuer",
    "Tiền tệ": "currency", "Mệnh giá": "face_value", "Kỳ hạn": "tenor", "Kỳ hạn còn lại (ngày)": "days_to_maturity",
    "Kỳ hạn còn lại": "time_to_maturity", "Ngày phát hành": "issue_date", "Ngày đáo hạn": "maturity_date",
    "Phương thức trả lãi": "coupon_method", "Kỳ hạn trả lãi": "coupon_period", "KL phát hành": "issued_quantity",
    "KL còn lưu hành": "outstanding_quantity", "Tổ chức lưu ký": "custodian", "Lãi suất phát hành (%/năm)": "issue_rate",
    "Đối tượng chào bán": "investor_type", "Đơn vị XHTN gần nhất": "rating_agency",
    "Kết quả XHTN gần nhất của trái phiếu": "rating", "Ngày hiệu lực": "rating_date",
    "Tiêu chuẩn bền vững": "sustainability_standard", "Đơn vị đánh giá độc lập": "independent_reviewer",
    # release: result of an offering
    "Khối lượng": "quantity", "Loại hình trả lãi": "interest_type", "Loại lãi suất": "rate_type",
    "Phương thức thanh toán lãi": "interest_payment_method", "Mua lại và hoán đổi": "buyback_or_swap",
    "Thị trường phát hành": "issue_market",
    # repurchase
    "Giá trị phát hành (theo mệnh giá)": "issued_value", "Giá trị TP đang lưu hành (theo mệnh giá)": "value_before_buyback",
    "Giá trị TP mua lại (theo mệnh giá)": "value_bought_back", "Số lượng TP đã mua lại (trái phiếu)": "quantity_bought_back",
    "Giá trị TP còn lại sau khi mua lại (theo mệnh giá)": "value_after_buyback",
    "Số lượng TP còn lại sau khi mua lại (trái phiếu)": "quantity_after_buyback", "Ngày thực hiện mua lại": "buyback_date",
    # conversion into shares
    "Giá trị TP phát hành (đồng)": "issued_value", "Giá trị TP phát hành": "issued_value",
    "Ngày thực hiện chuyển đổi": "conversion_date", "Ngày chốt DS trái chủ": "record_date",
    "Thời gian lưu ký, niêm yết, giao dịch trái phiếu chuyển đổi": "listing_period",
    "Giá trị TP được chuyển đổi (đồng)": "value_converted", "Giá trị TP được chuyển đổi": "value_converted",
    "Số lượng TP được chuyển đổi (trái phiếu)": "quantity_converted",
    "Giá trị TP sau chuyển đổi (đồng)": "value_after_conversion", "Giá trị TP sau chuyển đổi": "value_after_conversion",
    "Số lượng TP sau chuyển đổi (trái phiếu)": "quantity_after_conversion",
    # warrant
    "Ngày chốt danh sách người sở hữu trái phiếu": "record_date", "Ngày thực hiện quyền": "exercise_date",
    "Số lượng trái phiếu đã thực hiện quyền  (trái phiếu)": "quantity_exercised",
    "Giá trị TP đã thực hiện quyền (đồng)": "value_exercised",
    "Số lượng chứng quyền đã thực hiện (trái phiếu)": "warrants_exercised",
    "Số lượng chứng quyền đã phát hành (trái phiếu)": "warrants_issued",
    # company_list
    "Tên doanh nghiệp": "company_name", "Tên viết tắt": "short_name", "Loại hình doanh nghiệp": "company_type",
    "Lĩnh vực hoạt động": "sector", "Vốn điều lệ (VND)": "charter_capital_vnd", "Website": "website", "Điện thoại": "phone",
    "Fax": "fax", "Địa chỉ trụ sở": "head_office", "Tên người đại diện theo pháp luật": "legal_representative",
    "Kết quả XHTN gần nhất": "rating",
    # news lists
    "Mã TP liên quan": "related_bond_codes", "Tiêu đề tin": "title",
}


def in_english(df):
    """A staging table with English column names. A column HNX added since keeps its own name."""
    out = df.rename(columns=ENGLISH)
    twice = sorted(set(out.columns[out.columns.duplicated()]))
    if twice:
        raise ValueError(f"two columns of one table have the same English name: {', '.join(twice)}")
    return out


def hnx_names(column):
    """The HNX name(s) behind an English one, to look a column up on the HNX page."""
    return [hnx for hnx, name in ENGLISH.items() if name == column]

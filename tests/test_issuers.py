"""Pure pieces of the entity resolution."""
import pandas as pd

from src.transform import issuer_map as B
from src.transform import issuer_table as CO
from src.transform import issuer_names as N
from src.transform import issuer_registry as R


def test_names():
    assert N.fold_ascii(" Đồng Nai ") == "dong nai"
    assert N.split_former("CTCP X (tên cũ: CTCP Y, Công ty Z)") == ("CTCP X", ["CTCP Y", "Công ty Z"])
    assert N.norm_name("CTCP  Hưng Thịnh, Land") == "công ty cổ phần hưng thịnh land"
    assert N.loose_name("Công ty TNHH ABC") == "abc"


def test_registry_resolve():
    comp = pd.DataFrame({"company_name": ["VHM - CTCP VINHOMES", "TSC - CTCP TẬP ĐOÀN TASECO (tên cũ: CTCP DỊCH VỤ HÀNG KHÔNG THĂNG LONG)"]})
    reg = R.Registry(comp)
    assert reg.resolve("VHM - CTCP VINHOMES")[:2] == ("VHM", "registry")
    assert reg.resolve("Công ty cổ phần Vinhomes")[:2] == ("VHM", "same_name")
    assert reg.resolve("CTCP DỊCH VỤ HÀNG KHÔNG THĂNG LONG")[:2] == ("TSC", "renamed")
    assert reg.resolve("Công ty ABC")[1] == "unmatched"


def test_std_company_name():
    assert N.std_company_name("CÔNG TY CỔ PHẦN ĐẤT XANH MIỀN TRUNG") == "CTCP Đất Xanh Miền Trung"
    assert N.std_company_name("CTCP Đầu tư phát triển BĐS TMT") == "CTCP Đầu Tư Phát Triển Bất Động Sản TMT"
    assert N.std_company_name("CÔNG TƯ CỔ PHẦN ĐẦU TƯ XÂY DỰNG THÁI SƠN") == "CTCP Đầu Tư Xây Dựng Thái Sơn"
    assert N.std_company_name("Công ty TNHH Một thành viên Khách sạn Quốc tế") == "Công ty TNHH MTV Khách Sạn Quốc Tế"
    assert N.std_company_name("NH TMCP Phát triển thành phố Hồ Chí Minh ( HDBANK)") == \
        "Ngân hàng TMCP Phát Triển Thành Phố Hồ Chí Minh (HDBANK)"
    assert N.std_company_name("TẬP ĐOÀN VINGROUP - CÔNG TY CP") == "Tập Đoàn Vingroup - CTCP"
    assert N.std_company_name("CTCP Neo Floor (tên cũ: CTCP Pha Lê)") == "CTCP Neo Floor"
    assert N.std_company_name("CTCP BCG LAND", {"BCG"}) == "CTCP BCG Land"
    assert N.acronyms_of(["Công ty Cổ phần BCG LAND", "CTCP ĐẦU TƯ AN"]) == {"BCG"}


def test_companies():
    t, n = CO.add_new_companies(None, {"NVL": "CTCP NO VA", "NLPC": "CTCP NOVA LAND"}, str.lower, "new")
    assert n == 2 and list(t["company_name"]) == ["nlpc", "nvl"]
    t["group_name"] = ["Novaland", "novaland"]
    t2, n2 = CO.add_new_companies(t, {"NVL": "x", "ABC": "CTCP ABC"}, str.lower, "new")
    assert n2 == 1 and t2.loc[0, "group_name"] == "Novaland"
    g, gn, _ = CO.groups(t2, {"NVL": 5})
    assert g == {"NLPC": "G:novaland", "NVL": "G:novaland", "ABC": "G:ABC"} and gn["ABC"] == ""   # alone: no group name
    t3 = t2.assign(group_name=["X Group", "x group", ""])
    assert CO.groups(t3, {"NVL": 5})[0]["NLPC"] == "G:NVL"
    assert list(CO.sort_companies(t3)["issuer_id"]) == ["NLPC", "NVL", "ABC"]


def test_known_issuer_cases():
    """Known cases that used to live in data/qa/entity_known.csv (names as HNX writes them)."""
    reg = R.Registry(pd.DataFrame({"company_name": [
        "NEOC - Công ty CP Neo Floor (tên cũ là: CÔNG TY CỔ PHẦN SẢN XUẤT VÀ CÔNG NGHỆ VẬT LIỆU HOÀNG GIA PHA LÊ)",
        "PLP - CTCP SẢN XUẤT VÀ CÔNG NGHỆ NHỰA PHA LÊ",
        "TASC - CTCP TẬP ĐOÀN TASECO (tên cũ: CTCP DỊCH VỤ HÀNG KHÔNG THĂNG LONG )",
        "VHM - CTCP VINHOMES"]}))
    iid = lambda nm: reg.resolve(nm)[0]
    assert iid("CÔNG TY CỔ PHẦN SẢN XUẤT VÀ CÔNG NGHỆ VẬT LIỆU HOÀNG GIA PHA LÊ") == "NEOC"   # old name
    assert iid("Công ty CP Neo Floor (tên cũ là: CÔNG TY CỔ PHẦN SẢN XUẤT VÀ CÔNG NGHỆ VẬT LIỆU HOÀNG GIA PHA LÊ)") == "NEOC"
    assert iid("CTCP SẢN XUẤT VÀ CÔNG NGHỆ NHỰA PHA LÊ") == "PLP"                                # not Neo Floor
    assert iid("CTCP DỊCH VỤ HÀNG KHÔNG THĂNG LONG") == "TASC"
    assert iid("CTCP VINHOMES") == iid("VHM - CTCP VINHOMES") == "VHM"


def test_build_issuer_map():
    comp = pd.DataFrame({"company_name": ["NVL - CTCP TẬP ĐOÀN ĐẦU TƯ ĐỊA ỐC NO VA", "VHM - CTCP VINHOMES"]})
    bonds = pd.DataFrame({"bond_code": ["NVL1", "NVL2", "VHM1", "XYZ1"],
                          "issuer": ["CTCP Tập đoàn Đầu tư Địa ốc No Va"] * 2 + ["CTCP VINHOMES", "CTCP XYZ"]})
    old = pd.DataFrame({"issuer_id": ["NVL"], "hnx_name": ["x"], "company_name": ["CTCP Novaland"],
                        "group_name": ["Novaland"], "note": [""]})
    em, companies = B.build(comp, bonds, old, "new")
    assert list(em.columns) == ["bond_code", "company_name", "group_id", "group_name"]
    # a group of one company is a company alone: blank group_name
    assert em.set_index("bond_code")["group_id"].to_dict()["NVL1"] == "G:NVL"
    assert em.set_index("bond_code")["group_name"].to_dict()["NVL1"] == ""
    assert em.set_index("bond_code")["group_name"].to_dict()["VHM1"] == ""
    assert len(companies) == 3 and companies["note"].tolist().count("new") == 2

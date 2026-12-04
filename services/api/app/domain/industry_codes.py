"""行业代码对照表：《国民经济行业分类》GB/T 4754-2017 的门类与大类。

# 这份表干什么用

画像里的 ``industry`` 事实存的是 **大类代码**（两位数字，如 ``"39"``）或其组合写法
（门类字母 + 两位大类，如 ``"C39"``）——现有评测与政策条件都按这个口径写（``C39`` 是
计算机、通信和其他电子设备制造业）。惠说惠做要从企业描述里推断行业，模型**只能从这张
表里选**，选不到就追问，不允许自拟代码。

# 版本与来源

- 标准：GB/T 4754-2017，门类 20 个、大类 97 个；
- 门类代码为字母（A—T），大类代码为两位数字，组合写法是「门类字母 + 大类代码」；
- 内容整理自国家统计局公布的 2017 版目录。**第 1 号修改单未逐条核对**，本模块因此把
  版本串写成 :data:`STANDARD_VERSION`，随表一起进契约的 ``industryTableVersion``，等
  修改单核对完再升版本串（升版本串会让旧的推断结果在回读时显式对不上，而不是悄悄沿用）。

# 只读数据

本模块不含 I/O、不读环境变量；``ALLOWED_CODES`` 是校验用的唯一真源，助手返回的代码不在
里面就一律拒绝，与 ``FactKey`` 的校验方式一致。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: 版本串：进契约、进推断结果，随表变化。
STANDARD_VERSION = "GB/T 4754-2017"
STANDARD_SOURCE = "国家统计局《国民经济行业分类》GB/T 4754-2017"

_COMPOSITE = re.compile(r"^([A-T])(\d{2})$")
_MAJOR_ONLY = re.compile(r"^\d{2}$")


@dataclass(frozen=True, slots=True)
class IndustryMajor:
    """一个大类；``composite_code`` 是画像里常见的组合写法（如 ``C39``）。"""

    major_code: str
    name: str
    category_code: str
    category_name: str

    @property
    def composite_code(self) -> str:
        return f"{self.category_code}{self.major_code}"


_CATEGORIES: tuple[tuple[str, str, tuple[tuple[str, str], ...]], ...] = (
    ("A", "农、林、牧、渔业", (
        ("01", "农业"), ("02", "林业"), ("03", "畜牧业"), ("04", "渔业"),
        ("05", "农、林、牧、渔专业及辅助性活动"),
    )),
    ("B", "采矿业", (
        ("06", "煤炭开采和洗选业"), ("07", "石油和天然气开采业"),
        ("08", "黑色金属矿采选业"), ("09", "有色金属矿采选业"),
        ("10", "非金属矿采选业"), ("11", "开采专业及辅助性活动"), ("12", "其他采矿业"),
    )),
    ("C", "制造业", (
        ("13", "农副食品加工业"), ("14", "食品制造业"),
        ("15", "酒、饮料和精制茶制造业"), ("16", "烟草制品业"), ("17", "纺织业"),
        ("18", "纺织服装、服饰业"), ("19", "皮革、毛皮、羽毛及其制品和制鞋业"),
        ("20", "木材加工和木、竹、藤、棕、草制品业"), ("21", "家具制造业"),
        ("22", "造纸和纸制品业"), ("23", "印刷和记录媒介复制业"),
        ("24", "文教、工美、体育和娱乐用品制造业"), ("25", "石油、煤炭及其他燃料加工业"),
        ("26", "化学原料和化学制品制造业"), ("27", "医药制造业"),
        ("28", "化学纤维制造业"), ("29", "橡胶和塑料制品业"),
        ("30", "非金属矿物制品业"), ("31", "黑色金属冶炼和压延加工业"),
        ("32", "有色金属冶炼和压延加工业"), ("33", "金属制品业"),
        ("34", "通用设备制造业"), ("35", "专用设备制造业"), ("36", "汽车制造业"),
        ("37", "铁路、船舶、航空航天和其他运输设备制造业"),
        ("38", "电气机械和器材制造业"), ("39", "计算机、通信和其他电子设备制造业"),
        ("40", "仪器仪表制造业"), ("41", "其他制造业"), ("42", "废弃资源综合利用业"),
        ("43", "金属制品、机械和设备修理业"),
    )),
    ("D", "电力、热力、燃气及水生产和供应业", (
        ("44", "电力、热力生产和供应业"), ("45", "燃气生产和供应业"),
        ("46", "水的生产和供应业"),
    )),
    ("E", "建筑业", (
        ("47", "房屋建筑业"), ("48", "土木工程建筑业"), ("49", "建筑安装业"),
        ("50", "建筑装饰、装修和其他建筑业"),
    )),
    ("F", "批发和零售业", (("51", "批发业"), ("52", "零售业"))),
    ("G", "交通运输、仓储和邮政业", (
        ("53", "铁路运输业"), ("54", "道路运输业"), ("55", "水上运输业"),
        ("56", "航空运输业"), ("57", "管道运输业"), ("58", "多式联运和运输代理业"),
        ("59", "装卸搬运和仓储业"), ("60", "邮政业"),
    )),
    ("H", "住宿和餐饮业", (("61", "住宿业"), ("62", "餐饮业"))),
    ("I", "信息传输、软件和信息技术服务业", (
        ("63", "电信、广播电视和卫星传输服务"), ("64", "互联网和相关服务"),
        ("65", "软件和信息技术服务业"),
    )),
    ("J", "金融业", (
        ("66", "货币金融服务"), ("67", "资本市场服务"), ("68", "保险业"),
        ("69", "其他金融业"),
    )),
    ("K", "房地产业", (("70", "房地产业"),)),
    ("L", "租赁和商务服务业", (("71", "租赁业"), ("72", "商务服务业"))),
    ("M", "科学研究和技术服务业", (
        ("73", "研究和试验发展"), ("74", "专业技术服务业"), ("75", "科技推广和应用服务业"),
    )),
    ("N", "水利、环境和公共设施管理业", (
        ("76", "水利管理业"), ("77", "生态保护和环境治理业"), ("78", "公共设施管理业"),
        ("79", "土地管理业"),
    )),
    ("O", "居民服务、修理和其他服务业", (
        ("80", "居民服务业"), ("81", "机动车、电子产品和日用产品修理业"),
        ("82", "其他服务业"),
    )),
    ("P", "教育", (("83", "教育"),)),
    ("Q", "卫生和社会工作", (("84", "卫生"), ("85", "社会工作"))),
    ("R", "文化、体育和娱乐业", (
        ("86", "新闻和出版业"), ("87", "广播、电视、电影和录音制作业"),
        ("88", "文化艺术业"), ("89", "体育"), ("90", "娱乐业"),
    )),
    ("S", "公共管理、社会保障和社会组织", (
        ("91", "中国共产党机关"), ("92", "国家机构"), ("93", "人民政协、民主党派"),
        ("94", "社会保障"), ("95", "群众团体、社会团体和其他成员组织"),
        ("96", "基层群众自治组织"),
    )),
    ("T", "国际组织", (("97", "国际组织"),)),
)

#: 门类 → 名称。
CATEGORIES: dict[str, str] = {code: name for code, name, _ in _CATEGORIES}

#: 全部大类，按标准顺序。
MAJORS: tuple[IndustryMajor, ...] = tuple(
    IndustryMajor(
        major_code=major_code,
        name=major_name,
        category_code=category_code,
        category_name=category_name,
    )
    for category_code, category_name, majors in _CATEGORIES
    for major_code, major_name in majors
)

_BY_MAJOR: dict[str, IndustryMajor] = {item.major_code: item for item in MAJORS}
_BY_COMPOSITE: dict[str, IndustryMajor] = {item.composite_code: item for item in MAJORS}

#: 合法取值：两位大类代码与组合写法都收（画像既有数据两种写法都在用）。
ALLOWED_CODES: frozenset[str] = frozenset(_BY_MAJOR) | frozenset(_BY_COMPOSITE)


def normalize_code(raw: str) -> str | None:
    """把用户/模型给的写法归一成**组合写法**（``C39``）；不合法返回 ``None``。

    收三种：``C39``、``c39``（大小写不敏感）、``39``（只有大类代码时补上门类字母）。
    """

    text = (raw or "").strip().upper().replace(" ", "")
    match = _COMPOSITE.match(text)
    if match:
        item = _BY_COMPOSITE.get(text)
        return item.composite_code if item else None
    if _MAJOR_ONLY.match(text):
        item = _BY_MAJOR.get(text)
        return item.composite_code if item else None
    return None


def describe(code: str) -> dict[str, str] | None:
    """给一个合法代码（组合或大类写法），返回可展示的行业信息。"""

    normalized = normalize_code(code)
    if normalized is None:
        return None
    item = _BY_COMPOSITE[normalized]
    return {
        "code": item.composite_code,
        "majorCode": item.major_code,
        "majorName": item.name,
        "categoryCode": item.category_code,
        "categoryName": item.category_name,
        "standardVersion": STANDARD_VERSION,
    }


def search(text: str, *, limit: int = 8) -> list[IndustryMajor]:
    """按行业名称或描述里的关键词找候选，供助手给「候选列表」用。

    只做**子串匹配**（名称包含、或简称包含）；不做同义词扩展——同义词会变成一个需要维护
    的映射表，本期由模型在提示里挑表内条目，由服务端校验代码是否在 :data:`ALLOWED_CODES`。
    匹配不到就返回空列表，调用方据此追问，不猜。
    """

    query = (text or "").strip()
    if not query:
        return []
    hits = [item for item in MAJORS if query in item.name or item.name in query]
    if hits:
        return hits[:limit]
    # 退化一档：按字符二元组粗匹配，仍然只返回表内条目。
    grams = {query[i : i + 2] for i in range(len(query) - 1)} if len(query) > 1 else {query}
    scored = [
        (len(grams & {item.name[i : i + 2] for i in range(len(item.name) - 1)}), item)
        for item in MAJORS
    ]
    scored = [pair for pair in scored if pair[0] > 0]
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in scored[:limit]]


def table_digest() -> dict[str, object]:
    """表自身的元信息，进推断结果/契约，便于核对用的是哪一版。"""

    return {
        "standardVersion": STANDARD_VERSION,
        "source": STANDARD_SOURCE,
        "categoryCount": len(CATEGORIES),
        "majorCount": len(MAJORS),
    }

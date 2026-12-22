"""Dịch chữ trên bản vẽ tiếng Nhật sang tiếng Việt, tiếng Anh và các ngôn ngữ khác (Indonesia, Myanmar, Thái…):
Google Dịch + từ điển thuật ngữ kết cấu.

Cách dịch một dòng chữ (tiếng Việt, tiếng Anh; các ngôn ngữ khác xem PivotTranslator):
1. Cả dòng có trong từ điển (từ điển riêng của người dùng, rồi từ điển có sẵn) -> dùng luôn.
2. Tách dòng thành các mẩu: thuật ngữ có trong từ điển, số / quy cách (C-100×50×20×2.3, PL-9, 4-M20, X1…), quy tắc
   (2階 -> tầng 2) và phần chữ Nhật còn lại.
   - Không còn chữ Nhật nào ngoài thuật ngữ: ghép ngay trên máy, không cần Internet. Danh từ ghép tiếng Nhật đặt từ
     bổ nghĩa trước (梁天端 = dầm + đỉnh), tiếng Việt đặt sau (đỉnh dầm), nên chuỗi thuật ngữ liền nhau được đảo lại.
   - Còn chữ Nhật: thuật ngữ và số được thay bằng {0}, {1}… rồi mới gửi Google Dịch, sau đó điền lại. Google giữ
     nguyên các dấu này, nên thuật ngữ không bị dịch sai (Google dịch 通り芯 là "lõi đường phố", 母屋 là "nhà chính",
     ブレース là "niềng răng") và số không bị đổi (6.5 -> 6,5).
Kết quả của Google được nhớ trong %APPDATA%\\PDF2JWW\\dich_cache.json: lần sau không gửi lại.
"""
from __future__ import annotations

import html
import io
import json
import math
import os
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

# mã: (mã Google, tên, tên bằng chính ngôn ngữ đó, kiểu chữ – chọn font)
LANGUAGES = {
    "vi": ("vi", "Tiếng Việt", "", "latin"),
    "en": ("en", "English", "", "latin"),
    "id": ("id", "Tiếng Indonesia", "Bahasa Indonesia", "latin"),
    "my": ("my", "Tiếng Myanmar", "မြန်မာ", "mymr"),
    "tl": ("tl", "Tiếng Philippines", "Filipino", "latin"),
    "th": ("th", "Tiếng Thái", "ไทย", "thai"),
    "km": ("km", "Tiếng Khmer", "ខ្មែរ", "thai"),
    "lo": ("lo", "Tiếng Lào", "ລາວ", "thai"),
    "ne": ("ne", "Tiếng Nepal", "नेपाली", "indic"),
    "hi": ("hi", "Tiếng Hindi", "हिन्दी", "indic"),
    "bn": ("bn", "Tiếng Bengal", "বাংলা", "indic"),
    "si": ("si", "Tiếng Sinhala", "සිංහල", "indic"),
    "mn": ("mn", "Tiếng Mông Cổ", "Монгол", "latin"),
    "uz": ("uz", "Tiếng Uzbek", "Oʻzbekcha", "latin"),
    "zh-CN": ("zh-CN", "Tiếng Trung giản thể", "简体中文", "hans"),
    "zh-TW": ("zh-TW", "Tiếng Trung phồn thể", "繁體中文", "hant"),
    "ko": ("ko", "Tiếng Hàn", "한국어", "kore"),
    "pt": ("pt", "Tiếng Bồ Đào Nha", "Português", "latin"),
    "es": ("es", "Tiếng Tây Ban Nha", "Español", "latin"),
}
LANGS = tuple(LANGUAGES)
# font Windows ghi PDF đã dịch (thử lần lượt) và font của khung xem, theo kiểu chữ
SCRIPT_FONTS = {
    "latin": (("segoeui.ttf", "arial.ttf", "tahoma.ttf"), "Segoe UI"),
    "mymr": (("mmrtext.ttf",), "Myanmar Text"),
    "thai": (("LeelawUI.ttf", "leelawad.ttf", "tahoma.ttf"), "Leelawadee UI"),
    "indic": (("Nirmala.ttc", "Nirmala.ttf"), "Nirmala UI"),
    "hans": (("msyh.ttc", "simsun.ttc"), "Microsoft YaHei"),
    "hant": (("msjh.ttc", "mingliu.ttc", "msyh.ttc"), "Microsoft JhengHei"),
    "kore": (("malgun.ttf", "gulim.ttc"), "Malgun Gothic"),
}
DATA_DIR = Path(os.environ.get("APPDATA") or Path.home()) / "PDF2JWW"
CACHE_FILE = DATA_DIR / "dich_cache.json"
URL = "https://translate.googleapis.com/translate_a/t?client=gtx&sl={sl}&tl={tl}"
BATCH, BATCH_CHARS = 100, 4000         # mỗi lần gọi Google: tối đa 100 dòng / 4000 ký tự
TIMEOUT = 12
RETRY = (3, 10, 30)                    # giây chờ trước khi gọi lại khi Google báo bận

JP = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff66-\uff9f々〆ヵヶ]")
# dấu câu tiếng Nhật: tách mẩu, không phải số / quy cách
_JPUNCT = "、。・「」『』（）【】〔〕［］｛｝〈〉《》〜～：；！？　…‥，．"
_ALNUM = re.compile(r"[0-9A-Za-z０-９Ａ-Ｚａ-ｚ]")
_SEP = {"・": ", ", "、": ", ", "。": ". ", "，": ", ", "．": ". ", "（": " (", "）": ") ", "「": " “", "」": "” ",
        "『": " “", "』": "” ", "【": " [", "】": "] ", "　": " ", "～": " ~ ", "〜": " ~ ", "：": ": "}
_PH = re.compile(r"\{\s*(\d+)\s*\}")
_PH_RUN = re.compile(r"(?:\{\d+\}){2,}")

# Từ điển có sẵn: chữ Nhật | tiếng Việt | tiếng Anh. Thuật ngữ một chữ Hán chỉ dùng khi đứng riêng cả dòng, trừ
# các chữ trong TOKEN_SINGLES (hay đứng trong từ ghép: 鉄骨梁, 屋上階…).
GLOSSARY = """
図面|bản vẽ|drawing
図面名称|tên bản vẽ|drawing title
図面名|tên bản vẽ|drawing title
図名|tên bản vẽ|drawing title
図番|số bản vẽ|drawing no.
図面番号|số bản vẽ|drawing no.
縮尺|tỉ lệ|scale
日付|ngày|date
年月日|ngày tháng năm|date
工事名|tên công trình|project name
工事名称|tên công trình|project name
件名|tên công trình|project name
設計|thiết kế|design
設計者|người thiết kế|designer
製図|vẽ|drawn
作図|vẽ|drawn
検図|kiểm tra|checked
照査|kiểm tra|checked
承認|phê duyệt|approved
作成|lập|prepared
担当|phụ trách|in charge
備考|ghi chú|remarks
特記|ghi chú riêng|special note
特記事項|ghi chú riêng|special notes
特記なき限り|nếu không ghi chú khác|unless otherwise noted
注記|chú thích|notes
注意|lưu ý|note
凡例|chú giải|legend
改訂|sửa đổi|revision
変更|thay đổi|change
訂正|sửa|correction
追加|bổ sung|addition
削除|xoá|deleted
下記の通り|như sau|as follows
以下の通り|như sau|as follows
図の通り|như hình|as shown
配置図|mặt bằng tổng thể|site plan
案内図|bản đồ vị trí|location map
平面図|mặt bằng|floor plan
立面図|mặt đứng|elevation
断面図|mặt cắt|section
矩計図|mặt cắt chi tiết|detail section
詳細図|bản vẽ chi tiết|detail drawing
詳細|chi tiết|detail
部分詳細|chi tiết cục bộ|partial detail
拡大図|hình phóng to|enlarged view
姿図|hình dáng|view
展開図|hình khai triển|developed view
見上図|hình nhìn từ dưới|upward view
見上げ図|hình nhìn từ dưới|upward view
伏図|mặt bằng kết cấu|framing plan
基礎伏図|mặt bằng móng|foundation plan
床伏図|mặt bằng kết cấu sàn|floor framing plan
梁伏図|mặt bằng dầm|beam framing plan
屋根伏図|mặt bằng mái|roof plan
小屋伏図|mặt bằng kết cấu mái|roof framing plan
軸組図|bản vẽ khung trục|framing elevation
通り軸組図|bản vẽ khung trục|framing elevation
架構図|bản vẽ hệ khung|frame drawing
架構詳細図|chi tiết hệ khung|frame detail
構造図|bản vẽ kết cấu|structural drawing
構造標準図|bản vẽ kết cấu tiêu chuẩn|structural standard drawing
標準図|bản vẽ tiêu chuẩn|standard drawing
意匠図|bản vẽ kiến trúc|architectural drawing
設備図|bản vẽ cơ điện|MEP drawing
施工図|bản vẽ thi công|shop drawing
製作図|bản vẽ gia công|fabrication drawing
工作図|bản vẽ gia công|fabrication drawing
割付図|bản vẽ bố trí|layout drawing
一般図|bản vẽ chung|general drawing
仕様書|chỉ dẫn kỹ thuật|specifications
特記仕様書|chỉ dẫn kỹ thuật riêng|special specifications
部材リスト|danh sách cấu kiện|member list
部材表|bảng cấu kiện|member schedule
柱リスト|bảng cột|column schedule
梁リスト|bảng dầm|beam schedule
継手リスト|bảng mối nối|splice schedule
断面リスト|bảng tiết diện|section list
通り芯|đường trục|grid line
通り|trục|grid
芯|tim|center
芯々|tim-tim|center to center
柱芯|tim cột|column center
壁芯|tim tường|wall center
基準線|đường chuẩn|reference line
天端|đỉnh|top
梁天端|đỉnh dầm|top of beam
基礎天端|đỉnh móng|top of footing
柱天端|đỉnh cột|top of column
上端|mép trên|top
下端|mép dưới|bottom
床仕上|hoàn thiện sàn|floor finish
床仕上げ|hoàn thiện sàn|floor finish
地盤面|mặt đất|ground level
設計地盤面|mặt đất thiết kế|design ground level
最高高さ|chiều cao lớn nhất|maximum height
軒高|chiều cao diềm mái|eave height
階高|chiều cao tầng|floor height
階|tầng|floor
屋上|sân thượng|rooftop
屋根|mái|roof
地下|tầng hầm|basement
階段|cầu thang|stair
鉄骨階段|cầu thang thép|steel stair
庇|mái che|canopy
吹抜|thông tầng|void
吹抜け|thông tầng|void
開口|lỗ mở|opening
柱|cột|column
間柱|cột phụ|stud column
梁|dầm|beam
大梁|dầm chính|girder
小梁|dầm phụ|beam
片持梁|dầm công xôn|cantilever beam
片持ち梁|dầm công xôn|cantilever beam
梁成|chiều cao dầm|beam depth
つなぎ梁|dầm giằng|tie beam
繋ぎ梁|dầm giằng|tie beam
基礎梁|dầm móng|foundation beam
地中梁|dầm móng|grade beam
母屋|xà gồ|purlin
胴縁|xà gồ tường|girt
垂木|cầu phong|rafter
棟|nóc|ridge
軒|mái hiên|eave
軒桁|dầm diềm mái|eave beam
妻|đầu hồi|gable
妻梁|dầm đầu hồi|gable beam
ブレース|giằng|brace
水平ブレース|giằng ngang|horizontal brace
垂直ブレース|giằng đứng|vertical brace
鉛直ブレース|giằng đứng|vertical brace
方杖|thanh chống xiên|knee brace
基礎|móng|foundation
独立基礎|móng đơn|isolated footing
布基礎|móng băng|strip footing
べた基礎|móng bè|mat foundation
杭|cọc|pile
床|sàn|floor
スラブ|sàn|slab
床版|bản sàn|floor slab
壁|tường|wall
外壁|tường ngoài|exterior wall
内壁|tường trong|interior wall
耐力壁|tường chịu lực|shear wall
柱脚|chân cột|column base
柱頭|đầu cột|column head
仕口|nút liên kết|connection
継手|mối nối|splice
梁継手|mối nối dầm|beam splice
柱継手|mối nối cột|column splice
接合部|liên kết|joint
取合い|chỗ tiếp giáp|interface
取合|chỗ tiếp giáp|interface
部材|cấu kiện|member
鉄骨|thép|steel
鉄骨造|kết cấu thép|steel structure
造|kết cấu|structure
鉄筋コンクリート造|kết cấu bê tông cốt thép|reinforced concrete structure
鉄筋コンクリート|bê tông cốt thép|reinforced concrete
鉄筋|cốt thép|rebar
主筋|thép chủ|main bar
帯筋|thép đai cột|hoop
あばら筋|thép đai dầm|stirrup
補強筋|thép gia cường|reinforcing bar
かぶり厚|chiều dày lớp bảo vệ|concrete cover
かぶり厚さ|chiều dày lớp bảo vệ|concrete cover
コンクリート|bê tông|concrete
捨てコンクリート|bê tông lót|blinding concrete
捨コン|bê tông lót|blinding concrete
モルタル|vữa|mortar
無収縮モルタル|vữa không co ngót|non-shrink grout
均しモルタル|vữa san phẳng|leveling mortar
砕石|đá dăm|crushed stone
割栗石|đá hộc|rubble stone
プレート|bản thép|plate
鋼板|thép tấm|steel plate
ベースプレート|bản đế|base plate
ガセットプレート|bản mã|gusset plate
ガセット|bản mã|gusset
スプライスプレート|bản nối|splice plate
添板|bản ốp|splice plate
スチフナー|sườn tăng cứng|stiffener
スチフナ|sườn tăng cứng|stiffener
リブ|sườn|rib
リブプレート|bản sườn|rib plate
ダイアフラム|bản vách cứng|diaphragm
ダイヤフラム|bản vách cứng|diaphragm
通しダイアフラム|bản vách cứng xuyên|through diaphragm
内ダイアフラム|bản vách cứng trong|inner diaphragm
フランジ|bản cánh|flange
ウェブ|bản bụng|web
キャッププレート|bản bịt đầu|cap plate
裏当て金|tấm lót hàn|backing bar
エンドタブ|tấm chặn đầu hàn|end tab
スカラップ|lỗ khoét|scallop
角形鋼管|thép hộp vuông|square steel tube
鋼管|thép ống|steel pipe
円形鋼管|thép ống tròn|round steel pipe
H形鋼|thép hình H|H-section
溝形鋼|thép chữ U|channel
山形鋼|thép góc|angle
アングル|thép góc|angle
リップ溝形鋼|thép C|lipped channel
軽量形鋼|thép hình mỏng|light gauge steel
丸鋼|thép tròn|round bar
平鋼|thép dẹt|flat bar
フラットバー|thép dẹt|flat bar
縞鋼板|thép tấm chống trượt|checkered plate
チェッカープレート|thép tấm chống trượt|checkered plate
グレーチング|sàn lưới thép|grating
エキスパンドメタル|lưới thép kéo giãn|expanded metal
デッキプレート|tôn sàn deck|deck plate
折板|tôn sóng|folded plate
折板屋根|mái tôn sóng|folded plate roof
タイトフレーム|khung đỡ tôn|tight frame
鋼材|thép|steel
鋼種|mác thép|steel grade
材質|vật liệu|material
材料|vật liệu|material
材|vật liệu|material
ボルト|bu lông|bolt
高力ボルト|bu lông cường độ cao|high-strength bolt
トルシア形高力ボルト|bu lông TC cường độ cao|tension control bolt
中ボルト|bu lông thường|ordinary bolt
アンカーボルト|bu lông neo|anchor bolt
ナット|đai ốc|nut
座金|long đen|washer
ワッシャー|long đen|washer
溶接|hàn|welding
隅肉溶接|hàn góc|fillet weld
完全溶込み溶接|hàn ngấu hoàn toàn|complete penetration weld
完全溶け込み溶接|hàn ngấu hoàn toàn|complete penetration weld
部分溶込み溶接|hàn ngấu một phần|partial penetration weld
突合せ溶接|hàn đối đầu|butt weld
現場溶接|hàn tại công trường|field weld
工場溶接|hàn tại xưởng|shop weld
両面|hai mặt|both sides
片面|một mặt|one side
全周|toàn chu vi|all around
孔|lỗ|hole
ボルト孔|lỗ bu lông|bolt hole
長孔|lỗ ô van|slotted hole
ルーズ孔|lỗ ô van|slotted hole
ピッチ|bước|pitch
ゲージ|khoảng cách đường lỗ|gauge
縁端距離|khoảng cách mép|edge distance
へりあき|khoảng cách mép|edge distance
錆止め|chống gỉ|rust prevention
さび止め|chống gỉ|rust prevention
錆止め塗装|sơn chống gỉ|anti-rust paint
さび止め塗装|sơn chống gỉ|anti-rust paint
塗装|sơn|painting
溶融亜鉛めっき|mạ kẽm nhúng nóng|hot-dip galvanizing
亜鉛めっき|mạ kẽm|galvanizing
めっき|mạ|plating
耐火被覆|bọc chống cháy|fireproofing
仕上|hoàn thiện|finish
仕上げ|hoàn thiện|finish
防水|chống thấm|waterproofing
扉|cửa|door
ドア|cửa|door
窓|cửa sổ|window
サッシ|khung cửa|sash
シャッター|cửa cuốn|shutter
パネル|tấm|panel
雨樋|máng xối|gutter
竪樋|ống thoát nước mưa|downpipe
笠木|tấm úp đỉnh tường|coping
水切り|tấm chắn nước|flashing
手摺|lan can|handrail
手すり|lan can|handrail
タラップ|thang leo|ladder
点検口|cửa thăm|access hatch
分電盤|tủ điện|distribution board
寸法|kích thước|dimension
長さ|chiều dài|length
幅|chiều rộng|width
高さ|chiều cao|height
厚さ|chiều dày|thickness
重量|trọng lượng|weight
数量|số lượng|quantity
符号|ký hiệu|mark
記号|ký hiệu|symbol
名称|tên|name
箇所|vị trí|location
個所|vị trí|location
同上|như trên|ditto
以上|trở lên|or more
以下|trở xuống|or less
程度|khoảng|approx.
参照|xem|see
共通|chung|common
標準|tiêu chuẩn|standard
上部|phía trên|upper part
下部|phía dưới|lower part
新設|làm mới|new
既存|hiện có|existing
撤去|tháo dỡ|remove
現場|công trường|site
工場|xưởng|shop
現場合わせ|căn chỉnh tại công trường|fit on site
現場合せ|căn chỉnh tại công trường|fit on site
別途|riêng|separate
別途工事|hạng mục riêng|separate work
本工事|công trình này|this work
工事|công trình|construction
新築工事|công trình xây mới|new construction
増築工事|công trình mở rộng|extension work
改修工事|công trình cải tạo|renovation work
建物|công trình|building
倉庫|nhà kho|warehouse
事務所|văn phòng|office
住宅|nhà ở|house
敷地|khu đất|site
道路|đường|road
隣地境界線|ranh giới đất liền kề|boundary line
境界線|ranh giới|boundary line
荷重|tải trọng|load
積載荷重|hoạt tải|live load
固定荷重|tĩnh tải|dead load
強度|cường độ|strength
設計基準強度|cường độ thiết kế|design strength
平面|mặt bằng|plan
断面|mặt cắt|section
立面|mặt đứng|elevation
正面|mặt chính|front
側面|mặt bên|side
背面|mặt sau|rear
矢視|hướng nhìn|view
"""
TOKEN_SINGLES = set("柱梁床壁杭階造材芯")
# tiếng Anh rõ nghĩa hơn khi dịch tiếp sang ngôn ngữ khác: "beam" cũng là tia sáng, "column" cũng là cột báo,
# "plan" cũng là kế hoạch, "scale" cũng là quy mô (Google: 縮尺 -> 规模, 屋根伏図 -> "kế hoạch mái")
PIVOT_EN = {
    "梁": "structural beam", "小梁": "secondary structural beam", "梁天端": "top of structural beam",
    "梁継手": "structural beam splice", "梁成": "structural beam depth", "梁リスト": "structural beam schedule",
    "柱": "structural column", "柱リスト": "structural column schedule", "縮尺": "drawing scale",
    "平面図": "floor plan drawing", "立面図": "elevation drawing", "断面図": "section drawing",
    "詳細図": "detail drawing", "伏図": "framing plan drawing", "床伏図": "floor framing plan drawing",
    "梁伏図": "beam framing plan drawing", "屋根伏図": "roof plan drawing", "小屋伏図": "roof framing plan drawing",
    "基礎伏図": "foundation plan drawing", "軸組図": "framing elevation drawing",
    "通り軸組図": "framing elevation drawing", "配置図": "site plan drawing", "矩計図": "detailed section drawing",
    "展開図": "interior elevation drawing", "断面": "cross section", "立面": "elevation view", "平面": "plan view",
}
# nghĩa sai mà dịch ngược vẫn ra đúng chữ tiếng Anh (không phát hiện được): "beam" thành tia sáng, "gusset" thành
# miếng vải ở đũng quần
_FALSE_FRIENDS = (("beam", re.compile(r"အလင်း|ရောင်ခြည်|แสง|ແສງ|किरण|sinag|মরীচি|রশ্মি|ពន្លឺ|កាំរស្មី|ආලෝක|කිරණ|光束|광선")),
                  ("gusset", re.compile(r"เป้า|กางเกง|เสื้อ|လေပြင်း|ລົມ")))
# quy tắc: (mẫu, {ngôn ngữ: kết quả}) – {0} là con số
RULES = [
    (re.compile(r"地下\s*([0-9０-９]+)\s*階"), {"vi": "tầng hầm {0}", "en": "B{0}F"}),
    (re.compile(r"([0-9０-９]+)\s*階"), {"vi": "tầng {0}", "en": "{0}F"}),
]


def _builtin() -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {"vi": {}, "en": {}}
    for line in GLOSSARY.strip().splitlines():
        ja, vi, en = (x.strip() for x in line.split("|"))
        out["vi"][ja] = vi
        out["en"][ja] = en
    return out


BUILTIN = _builtin()


def base_lang(lang: str) -> str:
    """Mã ngôn ngữ gửi Google Dịch."""
    return LANGUAGES.get(lang, LANGUAGES["vi"])[0]


def user_glossary(lang: str) -> Path:
    """File từ điển riêng của người dùng cho ngôn ngữ `lang` (mỗi dòng: chữ Nhật = bản dịch)."""
    return DATA_DIR / f"tu_dien_{base_lang(lang)}.txt"


GLOSSARY_HEADER = """\
# Từ điển riêng ({name}) – mỗi dòng:  chữ Nhật = bản dịch      (dòng bắt đầu bằng # là ghi chú)
# Được ưu tiên hơn từ điển có sẵn và Google Dịch. Lưu file rồi chuyển lại, hoặc bật lại nút 文A Dịch ở khung xem.
# Ví dụ:
# {example}
"""
_EXAMPLES = {"vi": "胴縁 = xà gồ tường", "en": "胴縁 = wall girt", "id": "母屋 = gording"}


def glossary_header(lang: str) -> str:
    """Phần đầu của file từ điển riêng mới tạo."""
    return GLOSSARY_HEADER.format(name=LANGUAGES.get(lang, LANGUAGES["vi"])[1],
                                  example=_EXAMPLES.get(base_lang(lang), "胴縁 = …"))


def lang_label(lang: str) -> str:
    """Tên ngôn ngữ trong ô chọn: "Tiếng Myanmar – မြန်မာ"."""
    from i18n import t
    _, name, native, _ = LANGUAGES.get(lang, LANGUAGES["vi"])
    return f"{t(name)} – {native}" if native else t(name)


def font_file(lang: str) -> str | None:
    """Font Windows có đủ chữ của ngôn ngữ `lang` để ghi bản dịch vào PDF."""
    windir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    files, _ = SCRIPT_FONTS[LANGUAGES.get(lang, LANGUAGES["vi"])[3]]
    for name in files + SCRIPT_FONTS["latin"][0]:
        if (windir / name).is_file():
            return str(windir / name)
    return None


def tk_family(lang: str) -> str:
    """Font của bản dịch phủ lên khung xem."""
    return SCRIPT_FONTS[LANGUAGES.get(lang, LANGUAGES["vi"])[3]][1]


def ascii_text(s: str) -> str:
    """Bỏ dấu tiếng Việt (máy không có font đủ dấu để ghi PDF đã dịch)."""
    s = s.replace("đ", "d").replace("Đ", "D")
    s = "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")
    s = unicodedata.normalize("NFC", s)
    return "".join(c if _cp932(c) else "?" for c in s)


def _cp932(c: str) -> bool:
    try:
        c.encode("cp932")
        return True
    except UnicodeEncodeError:
        return False


def has_japanese(s: str) -> bool:
    return bool(JP.search(s))


# --------------------------------------------------------------------------- bộ nhớ kết quả của Google

_lock = threading.Lock()
_cache: dict[str, dict[str, str]] | None = None
_dirty = False


def _load_cache() -> dict:
    global _cache
    if _cache is None:
        try:
            data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
            _cache = {k: v for k, v in data.items() if isinstance(v, dict)} if isinstance(data, dict) else {}
        except (OSError, ValueError):
            _cache = {}
    return _cache


def save_cache() -> None:
    """Ghi bộ nhớ bản dịch xuống đĩa (nếu có gì mới)."""
    global _dirty
    with _lock:
        if not _dirty or _cache is None:
            return
        try:
            CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = CACHE_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(_cache, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            os.replace(tmp, CACHE_FILE)
            _dirty = False
        except OSError:
            pass


def google(texts: list[str], tl: str, sl: str = "ja") -> list[str]:
    """Dịch một lô dòng chữ (mặc định từ tiếng Nhật) bằng Google Dịch. Lỗi mạng -> OSError / ValueError."""
    body = urllib.parse.urlencode([("q", s) for s in texts]).encode("utf-8")
    for wait in RETRY + (None,):         # Google báo bận (dịch cả cuốn sách: hàng trăm lần gọi): chờ rồi gọi lại
        req = urllib.request.Request(URL.format(sl=sl, tl=tl), data=body, headers={
            "User-Agent": "Mozilla/5.0", "Content-Type": "application/x-www-form-urlencoded;charset=utf-8"})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                data = json.loads(r.read().decode("utf-8"))
            break
        except (urllib.error.HTTPError, TimeoutError) as exc:
            if wait is None or (isinstance(exc, urllib.error.HTTPError) and exc.code not in (429, 500, 502, 503)):
                raise
            time.sleep(wait)
    if isinstance(data, str):
        data = [data]
    out = [d[0] if isinstance(d, list) else d for d in data]
    if len(out) != len(texts) or not all(isinstance(s, str) for s in out):
        raise ValueError("Google Dịch trả về kết quả không khớp")
    return out


# --------------------------------------------------------------------------- tách mẩu, ghép bản dịch

class _Tok:
    __slots__ = ("kind", "src", "val")

    def __init__(self, kind: str, src: str, val: str = ""):
        self.kind, self.src, self.val = kind, src, val      # G thuật ngữ | N số, quy cách | R quy tắc | J | S


def _is_jp(c: str) -> bool:
    return bool(JP.match(c))


def _other(c: str) -> bool:
    """Ký tự thuộc mẩu số / quy cách (không phải chữ Nhật, khoảng trắng hay dấu câu tiếng Nhật)."""
    return not (c.isspace() or _is_jp(c) or c in _JPUNCT)


class Translator:
    """Bộ dịch cho một ngôn ngữ đích; dùng chung giữa khung xem và bộ chuyển đổi (an toàn với nhiều luồng)."""

    def __init__(self, lang: str):
        self.lang = lang if lang in LANGS else "vi"
        self.tl = base_lang(self.lang)
        self.gl = "vi" if self.tl == "vi" else "en"     # ngôn ngữ của từ điển có sẵn
        self.reorder = self.gl == "vi"       # tiếng Việt: từ chính đứng trước, từ bổ nghĩa đứng sau
        self._user: dict[str, str] = {}
        self._user_stamp = None
        self._table: dict[str, str] = {}
        self._maxlen = 1

    # ----- từ điển
    def _refresh(self):
        path = user_glossary(self.lang)
        try:
            stamp = path.stat().st_mtime
        except OSError:
            stamp = None
        if stamp == self._user_stamp and self._table:
            return
        user = {}
        if stamp is not None:
            try:
                for line in path.read_text(encoding="utf-8-sig").splitlines():
                    line = line.strip()
                    if not line or line.startswith("#"):
                        continue
                    for sep in ("=", "\t", "|"):
                        if sep in line:
                            ja, tr = line.split(sep, 1)
                            if ja.strip() and tr.strip():
                                user[ja.strip()] = tr.strip()
                            break
            except (OSError, UnicodeDecodeError):
                pass
        self._user, self._user_stamp = user, stamp
        self._table = {**BUILTIN[self.gl], **(PIVOT_EN if self.tl != self.gl else {}), **user}
        self._maxlen = max(map(len, self._table), default=1)

    def stamp(self):
        """Dấu thời gian của từ điển riêng (đổi từ điển -> các bản dịch đã hiện phải làm lại)."""
        self._refresh()
        return self._user_stamp

    def _term(self, text: str, i: int) -> str | None:
        for n in range(min(self._maxlen, len(text) - i), 0, -1):
            key = text[i:i + n]
            if key in self._table and (n > 1 or key in TOKEN_SINGLES or key in self._user):
                return key
        return None

    def tokens(self, text: str) -> list[_Tok]:
        toks: list[_Tok] = []
        i, n = 0, len(text)
        while i < n:
            for rx, out in RULES:
                m = rx.match(text, i)
                if m:
                    num = unicodedata.normalize("NFKC", m.group(1))
                    toks.append(_Tok("R", m.group(0), out[self.gl].format(num)))
                    i = m.end()
                    break
            else:
                key = self._term(text, i)
                if key:
                    toks.append(_Tok("G", key, self._table[key]))
                    i += len(key)
                    continue
                c = text[i]
                if _other(c):
                    j = i
                    while j < n and _other(text[j]):
                        j += 1
                    run = text[i:j]
                    toks.append(_Tok("N" if _ALNUM.search(run) else "S", run, run))
                    i = j
                elif _is_jp(c):
                    if toks and toks[-1].kind == "J":
                        toks[-1].src += c
                    else:
                        toks.append(_Tok("J", c))
                    i += 1
                else:
                    toks.append(_Tok("S", c, _SEP.get(c, unicodedata.normalize("NFKC", c))))
                    i += 1
        return toks

    def _chain(self, toks: list[_Tok]) -> str:
        """Ghép một chuỗi mẩu đứng liền nhau (không có dấu cách / dấu câu ở giữa)."""
        if not self.reorder:
            return " ".join(t.val for t in toks)
        phrases, cur = [], {"pre": [], "g": [], "post": []}
        for tok in toks:
            if tok.kind == "G":
                if cur["post"]:
                    phrases.append(cur)
                    cur = {"pre": [], "g": [], "post": []}
                cur["g"].append(tok.val)
            elif cur["g"]:
                cur["post"].append(tok.val)          # quy cách sau danh từ: ガセットPL-9 -> bản mã PL-9
            else:
                cur["pre"].append(tok.val)           # số trước danh từ: X1通り -> trục X1, 2階 -> tầng 2
        phrases.append(cur)
        return " ".join(" ".join(p["g"][::-1] + p["pre"] + p["post"]) for p in phrases)

    def _compose(self, toks: list[_Tok]) -> str:
        out, chain = [], []
        for tok in toks + [_Tok("S", "")]:
            if tok.kind in "GNR":
                chain.append(tok)
                continue
            if chain:
                out.append(" " + self._chain(chain) + " ")
                chain = []
            out.append(tok.val)
        return _tidy("".join(out))

    # ----- dịch
    def translate_many(self, texts) -> "Result":
        """Dịch các dòng chữ (bỏ qua dòng không có chữ Nhật). Mất mạng: dòng nào cần Google thì bỏ trống."""
        self._refresh()
        res = Result()
        pending: dict[str, tuple[list[_Tok], list[_Tok]]] = {}     # chuỗi gửi Google -> (mẩu, mẩu giữ chỗ)
        jobs: list[tuple[str, str]] = []                          # (chữ gốc, chuỗi gửi Google)
        for text in dict.fromkeys(texts):
            src = text.strip()
            if not src or not JP.search(src):
                continue
            whole = self._table.get(src)
            if whole is not None:
                res.add(text, _cap(whole), local=True)
                continue
            toks = self.tokens(src)
            if not any(t.kind == "J" for t in toks):
                res.add(text, _cap(self._compose(toks)), local=True)
                continue
            holders = [t for t in toks if t.kind in "GNR"]
            q = "".join("{%d}" % holders.index(t) if t.kind in "GNR" else t.src for t in toks)
            pending[q] = (toks, holders)
            jobs.append((text, q))
        if jobs:
            got = self._google_cached(list(dict.fromkeys(q for _, q in jobs)), res)
            retry = []
            for text, q in jobs:
                out = got.get(q)
                if out is None:
                    continue
                filled = self._fill(out, pending[q][1])
                if filled is None:                     # Google làm mất / lặp dấu giữ chỗ: dịch nguyên dòng
                    retry.append(text)
                else:
                    res.add(text, _cap(filled), local=False)
            if retry:
                raw = self._google_cached([r.strip() for r in retry], res)
                for text in retry:
                    out = raw.get(text.strip())
                    if out:
                        res.add(text, _cap(_tidy(out)), local=False)
        save_cache()
        return res

    def _fill(self, out: str, holders: list[_Tok]) -> str | None:
        found = [int(m.group(1)) for m in _PH.finditer(out)]
        if sorted(found) != list(range(len(holders))):
            return None
        out = _PH.sub(lambda m: "{%s}" % m.group(1), out)
        if self.reorder:                                   # "{0}{1}" Google để nguyên thứ tự: ghép như từ ghép
            out = _PH_RUN.sub(lambda m: " " + self._chain([holders[int(k)] for k in re.findall(r"\d+", m.group(0))])
                              + " ", out)
        out = _PH.sub(lambda m: " " + holders[int(m.group(1))].val + " ", out)
        return _tidy(out)

    def _google_cached(self, queries: list[str], res: "Result", sl: str = "ja", tl: str | None = None
                       ) -> dict[str, str]:
        tl = tl or self.tl
        section = tl if sl == "ja" else f"{sl}>{tl}"
        with _lock:
            cache = _load_cache().setdefault(section, {})
            got = {q: cache[q] for q in queries if q in cache}
        todo = [q for q in queries if q not in got]
        batches, cur, size = [], [], 0
        for q in todo:
            if cur and (len(cur) >= BATCH or size + len(q) > BATCH_CHARS):
                batches.append(cur)
                cur, size = [], 0
            cur.append(q)
            size += len(q)
        if cur:
            batches.append(cur)
        global _dirty
        for b in batches:
            if res.error:
                break
            try:
                outs = google(b, tl, sl)
            except (OSError, ValueError) as exc:          # mất mạng, bị chặn, Google trả lỗi…
                res.error = _err_text(exc)
                break
            res.requests += 1
            with _lock:
                cache = _load_cache().setdefault(section, {})
                for q, o in zip(b, outs):
                    cache[q] = o
                    got[q] = o
                _dirty = True
        return got


class PivotTranslator(Translator):
    """Các ngôn ngữ khác (Indonesia, Myanmar, Thái…): chưa có từ điển có sẵn, nên dịch qua tiếng Anh.

    1. Chữ Nhật -> câu tiếng Anh như khi dịch sang tiếng Anh, nhưng mỗi cụm thuật ngữ liền nhau (鉄骨梁 = steel beam),
       mỗi số / quy cách và mỗi từ trong từ điển riêng của ngôn ngữ đích giữ chỗ bằng {0}, {1}…
    2. Cụm thuật ngữ tiếng Anh được dịch riêng rồi dịch ngược lại sang tiếng Anh để kiểm tra. Google dịch rời từng
       thuật ngữ hay sai: "beam" sang tiếng Myanmar, tiếng Philippines là "tia sáng", "gusset" sang tiếng Myanmar là
       "gió mạnh", sang tiếng Indonesia là "nút thắt".
    3. Câu tiếng Anh -> ngôn ngữ đích bằng Google Dịch: thuật ngữ kiểm tra đúng được ghi thẳng vào câu (Google dịch
       theo ngữ cảnh); thuật ngữ không qua được kiểm tra, số và quy cách vẫn giữ chỗ, điền lại sau – thuật ngữ đó để
       nguyên tiếng Anh.
    """

    def translate_many(self, texts) -> "Result":
        self._refresh()
        res = Result()
        jobs = []                 # [chữ gốc, mẩu giữ chỗ, câu tiếng Anh có {k}, câu gửi Google ja->en, là câu]
        for text in dict.fromkeys(texts):
            src = text.strip()
            if not src or not JP.search(src):
                continue
            if src in self._user:
                res.add(text, self._user[src], local=True)
                continue
            toks = self._units(self.tokens(src))
            holders = [t for t in toks if t.kind in "CGNR"]
            ph = {id(t): "{%d}" % k for k, t in enumerate(holders)}
            if any(t.kind == "J" for t in toks):
                jobs.append([text, holders, None, "".join(ph.get(id(t), t.src) for t in toks), True])
            else:                         # chỉ có thuật ngữ, số: điền bản dịch từng thuật ngữ, không dịch cả dòng
                jobs.append([text, holders, _tidy("".join(f" {ph[id(t)]} " if id(t) in ph else t.val
                                                          for t in toks)), None, False])
        # 1. chữ Nhật -> tiếng Anh (dòng có chữ Nhật ngoài thuật ngữ)
        direct = []                       # Google làm mất dấu giữ chỗ: dịch thẳng chữ Nhật sang ngôn ngữ đích
        qs = list(dict.fromkeys(j[3] for j in jobs if j[3] is not None))
        if qs:
            got = self._google_cached(qs, res, tl="en")
            for j in jobs:
                out = got.get(j[3]) if j[3] is not None else None
                if out is not None:
                    if _ph_ok(out, len(j[1])):
                        j[2] = _tidy(_PH.sub(lambda m: "{%d}" % int(m.group(1)), out))
                    else:
                        direct.append(j[0])
        # 2. cụm thuật ngữ tiếng Anh -> ngôn ngữ đích (kiểm tra bằng dịch ngược)
        terms = self._terms(list(dict.fromkeys(t.val for j in jobs if j[2] for t in j[1] if t.kind == "C")), res)

        # 3. câu tiếng Anh -> ngôn ngữ đích
        ready = []                        # (chữ gốc, mẩu còn giữ chỗ, câu gửi Google en->đích, câu tiếng Anh đầy đủ)
        for text, holders, tpl, _, sentence in jobs:
            if not tpl:
                continue
            keep = []

            def sub(m, holders=holders, keep=keep, sentence=sentence):
                h = holders[int(m.group(1))]
                if sentence and h.kind == "C" and terms.get(h.val, h.val) != h.val:
                    return " " + h.val + " "          # thuật ngữ đã kiểm tra: để Google dịch theo ngữ cảnh câu
                keep.append(_Tok(h.kind, h.src, terms.get(h.val, h.val) if h.kind == "C" else h.val))
                return " {%d} " % (len(keep) - 1)
            ready.append((text, keep, _tidy(_PH.sub(sub, tpl)),
                          _tidy(_PH.sub(lambda m, hs=holders: " " + hs[int(m.group(1))].val + " ", tpl))))
        qs = list(dict.fromkeys(q for _, _, q, _ in ready if re.search(r"[^\W\d_]", _PH.sub("", q))))
        got = self._google_cached(qs, res, sl="en") if qs else {}
        raw = []                          # (chữ gốc, câu tiếng Anh đầy đủ) khi Google làm mất dấu giữ chỗ
        for text, keep, q, eng in ready:
            out = got.get(q, q if q not in qs else None)
            if out is None:
                continue
            if _ph_ok(out, len(keep)):
                res.add(text, _cap(_tidy(_PH.sub(lambda m: " " + keep[int(m.group(1))].val + " ", out))),
                        local=False)
            else:
                raw.append((text, eng))
        if raw:
            got = self._google_cached(list(dict.fromkeys(e for _, e in raw)), res, sl="en")
            for text, eng in raw:
                if got.get(eng):
                    res.add(text, _cap(_tidy(got[eng])), local=False)
        if direct:
            got = self._google_cached([d.strip() for d in direct], res)
            for text in direct:
                if got.get(text.strip()):
                    res.add(text, _cap(_tidy(got[text.strip()])), local=False)
        save_cache()
        return res

    def _units(self, toks: list[_Tok]) -> list[_Tok]:
        """Gộp các thuật ngữ đứng liền nhau thành một cụm (kiểu "C"): 鉄骨梁 -> "steel beam"."""
        out: list[_Tok] = []
        for t in toks:
            if t.kind == "G" and t.src not in self._user:
                if out and out[-1].kind == "C":
                    out[-1].src += t.src
                    out[-1].val += " " + t.val
                else:
                    out.append(_Tok("C", t.src, t.val))
            else:
                out.append(t)
        return out

    def _terms(self, phrases: list[str], res: "Result") -> dict[str, str]:
        """Cụm thuật ngữ tiếng Anh -> ngôn ngữ đích; dịch ngược không ra đúng cụm tiếng Anh thì giữ tiếng Anh."""
        global _dirty
        section = f"term>{self.tl}"
        with _lock:
            cache = _load_cache().setdefault(section, {})
            done = {p: cache[p] for p in phrases if p in cache}
        todo = [p for p in phrases if p not in done]
        if not todo:
            return done
        fwd = self._google_cached(todo, res, sl="en")
        outs = list(dict.fromkeys(fwd[p] for p in todo if fwd.get(p)))
        back = self._google_cached(outs, res, sl=self.tl, tl="en") if outs else {}
        with _lock:
            cache = _load_cache().setdefault(section, {})
            for p in todo:
                o = fwd.get(p)
                b = back.get(o) if o else None
                if b is None:
                    continue
                if p[:1].islower() and o[:1].isupper() and not o[:2].isupper():
                    o = o[0].lower() + o[1:]          # "Balok" -> "balok": giữa câu viết thường
                ok = _same_meaning(p, b) and not any(w in p and rx.search(o) for w, rx in _FALSE_FRIENDS)
                done[p] = cache[p] = o if ok else p
                _dirty = True
        return done


def _ph_ok(out: str, n: int) -> bool:
    """Bản dịch còn đủ các dấu giữ chỗ {0}…{n-1}, mỗi dấu một lần."""
    return sorted(int(m.group(1)) for m in _PH.finditer(out)) == list(range(n))


_STOP = {"a", "an", "the", "of", "for", "to", "on", "in", "at", "and", "with", "by"}
# từ đồng nghĩa khi so bản dịch ngược ("judul gambar" -> "image title" vẫn là "drawing title")
_SYN = {"image": "drawing", "picture": "drawing", "figure": "drawing", "diagram": "drawing", "girder": "beam",
        "pillar": "column", "based": "base", "axis": "grid", "number": "no", "map": "plan", "layout": "plan"}


def _words(s: str) -> set[str]:
    out = set()
    for w in re.findall(r"[a-z0-9]+", s.lower()):
        if w in _STOP:
            continue
        if len(w) > 4 and w.endswith("ies"):
            w = w[:-3] + "y"
        elif len(w) > 3 and w.endswith("es") and w[-3] in "sxz":
            w = w[:-2]
        elif len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        out.add(_SYN.get(w, w))
    return out


_OPTIONAL = {"drawing", "structural", "view"}      # chữ thêm cho rõ nghĩa (PIVOT_EN): dịch ngược thiếu cũng được


def _same_meaning(a: str, b: str) -> bool:
    """Bản dịch ngược `b` cùng các từ với cụm tiếng Anh `a` (bỏ mạo từ, giới từ, số nhiều; thiếu chữ thêm cho rõ
    nghĩa cũng được): "top of beam" = "The top of the beam", "roof plan drawing" = "Roof plan"."""
    wa, wb = _words(a), _words(b)
    return bool(wa) and (wa == wb or (wb <= wa and wa - wb <= _OPTIONAL and bool(wb - _OPTIONAL)))


class Result:
    """Kết quả dịch: map {chữ gốc: bản dịch}, số dòng dịch theo từ điển / bằng Google, lỗi mạng (nếu có)."""

    def __init__(self):
        self.map: dict[str, str] = {}
        self.local = 0
        self.online = 0
        self.requests = 0
        self.error = ""

    def add(self, text: str, out: str, local: bool):
        if out:
            self.map[text] = out
            if local:
                self.local += 1
            else:
                self.online += 1

    def get(self, text: str) -> str | None:
        return self.map.get(text)


def _err_text(exc: Exception) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        return f"HTTP {exc.code}"
    if isinstance(exc, urllib.error.URLError):
        return str(exc.reason)
    return str(exc)


def _tidy(s: str) -> str:
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"\s+([,.;:!?)\]%”])", r"\1", s)
    s = re.sub(r"([(\[“])\s+", r"\1", s)
    s = re.sub(r"\u200b", "", s)
    return s


def _cap(s: str) -> str:
    """Viết hoa chữ cái đầu (bỏ qua ký hiệu đứng trước: "* lỗ bu lông…" -> "* Lỗ bu lông…")."""
    m = re.match(r"[^\w]*", s)
    i = m.end() if m else 0
    return s[:i] + s[i].upper() + s[i + 1:] if i < len(s) and s[i].isalpha() and s[i].islower() else s


_translators: dict[str, Translator] = {}


def get(lang: str) -> Translator:
    """Bộ dịch dùng chung cho ngôn ngữ `lang`."""
    lang = lang if lang in LANGUAGES else "vi"
    with _lock:
        if lang not in _translators:
            _translators[lang] = (Translator if base_lang(lang) in ("vi", "en") else PivotTranslator)(lang)
        return _translators[lang]


def summary(res: Result, lang_name: str) -> list[str]:
    """Các dòng cảnh báo / thông tin cho nhật ký."""
    from i18n import t
    out = []
    n = res.local + res.online
    if n:
        out.append(t("Đã dịch {n} dòng chữ sang {lang}: {l} theo từ điển, {g} bằng Google Dịch.",
                     n=n, lang=lang_name, l=res.local, g=res.online))
    if res.error:
        out.append(t("Không kết nối được Google Dịch ({e}) – các dòng cần Google chưa được dịch.", e=res.error))
    return out


def lang_name(lang: str) -> str:
    """Tên ngôn ngữ giữa câu: "tiếng Myanmar"."""
    from i18n import t
    if lang in ("vi", "en"):
        return {"vi": t("tiếng Việt"), "en": t("tiếng Anh")}[lang]
    name = t(LANGUAGES.get(lang, (lang, lang))[1])
    return name[:1].lower() + name[1:] if name.startswith("Tiếng ") else name


# --------------------------------------------------------------------------- chữ trên trang PDF (khung xem, PDF dịch)

def page_items(page) -> list[dict]:
    """Các dòng chữ Nhật trên trang (chữ thật và chữ OCR đã gắn vào trang), như bộ chuyển đổi đọc:
    {text, bbox (toạ độ PDF chưa xoay), view (toạ độ trang đã xoay), angle (độ, ngược chiều kim đồng hồ, theo hình
    đang xem), size, vertical}."""
    import pymupdf

    import ocr
    import refine
    data = ocr.text_dict(page, "rawdict", flags=pymupdf.TEXT_PRESERVE_WHITESPACE)
    spans = []
    for block in data["blocks"]:
        sp = [dict(text=text, origin=origin, bbox=bbox, dir=tuple(line["dir"]), size=s["size"], color=s.get("color", 0))
              for line in block.get("lines", []) for s in line["spans"] for text, origin, bbox in refine.span_pieces(s, join_letters=True)]
        spans.extend(x for x in refine.merge_spans(sp) if x["text"].strip())
    m = page.rotation_matrix
    for s in spans:
        c = ((s["bbox"].tl + s["bbox"].br) / 2) * m
        s["center"] = (c.x, c.y)
    # chữ dọc ghi từng chữ một (bản vẽ Jw_cad, CAD khác) có thể cách nhau tới ~1,8 cỡ chữ
    groups = refine.find_vertical(spans, max_step=2.2)
    in_group = {i for g in groups for i in g}
    items = []
    for g in groups:
        chars = [spans[i] for i in g]
        box = pymupdf.Rect(chars[0]["bbox"])
        for c in chars[1:]:
            box |= c["bbox"]
        items.append(dict(text="".join(c["text"].strip() for c in chars), bbox=box, view=box * m, angle=-90.0,
                          size=chars[0]["size"], vertical=True))
    for i, s in enumerate(spans):
        if i in in_group or not JP.search(s["text"]):
            continue
        dx, dy = s["dir"]
        v = pymupdf.Point(dx, dy) * m - pymupdf.Point(0, 0) * m
        items.append(dict(text=s["text"].strip(), bbox=s["bbox"], view=s["bbox"] * m,
                          angle=math.degrees(math.atan2(-v.y, v.x)), size=s["size"], vertical=False))
    return items


LINE = 1.25                            # chiều cao dòng bản dịch trong PDF / cỡ chữ


def translate_prose(texts, lang: str) -> Result:
    """Đoạn văn (trang tài liệu): Google dịch thẳng cả đoạn theo ngữ cảnh – giữ chỗ thuật ngữ như với bản vẽ làm câu
    văn vỡ (断面積 thành "tích mặt cắt", 構造 tách thành 構 + 造). Cả đoạn trùng một mục từ điển (nhãn hình, tiêu đề
    ngắn) thì dùng từ điển. Số thập phân giữ dấu chấm như bản gốc (Google: 0.2% -> 0,2%)."""
    tr = get(lang)
    tr._refresh()
    table = tr._table if tr.tl == tr.gl else tr._user        # ngôn ngữ dịch qua tiếng Anh: chỉ từ điển riêng
    res = Result()
    todo = []
    for text in dict.fromkeys(texts):
        src = text.strip()
        if not src or not JP.search(src):
            continue
        if table.get(src):
            res.add(text, _cap(table[src]), local=True)
        else:
            todo.append(text)
    got = tr._google_cached(list(dict.fromkeys(t.strip() for t in todo)), res) if todo else {}
    for text in todo:
        out = got.get(text.strip())
        if out:
            out = out.replace("``", "“").replace("''", "”")     # Google đổi 「」 thành ``…''
            res.add(text, _cap(_decimals(text, _tidy(out))), local=False)
    save_cache()
    return res


def _decimals(src: str, out: str) -> str:
    for m in set(re.findall(r"\d+\.\d+", src)):
        comma = m.replace(".", ",")
        if comma in out and m not in out:
            out = out.replace(comma, m)
    return out


def translate_page(page, lang: str, src=None, use_ocr: bool = True, font=None) -> tuple[list[dict], Result, int]:
    """Chữ Nhật trên trang cùng bản dịch, để phủ lên trang (PDF đã dịch, nút 文A Dịch của khung xem).

    Bản vẽ: từng dòng – {kind "line", text, dst, bbox (toạ độ PDF chưa xoay), view (toạ độ trang đã xoay), angle}.
    Trang tài liệu / trang scan (doctrans): từng đoạn văn – {kind "para", text, dst, view (khung đoạn), fs (cỡ chữ
    vừa khung), bg (màu nền giấy)}. Trả về (các mục có bản dịch, kết quả dịch, số dòng / đoạn chữ Nhật tìm thấy)."""
    import pymupdf

    import doctrans
    import ocr
    if doctrans.is_document(page):
        if doctrans.needs_ocr(page):
            if not ocr.available():
                res = Result()
                res.error = "Windows không có OCR tiếng Nhật – không đọc được chữ trên trang scan"
                return [], res, 0
            lines, _ = doctrans.scan_lines(page)
        else:
            lines = doctrans.text_lines(page)
        segs = [] if doctrans.needs_ocr(page) else doctrans.rules(page)
        blocks = [b for b in doctrans.paragraphs(lines, segs) if JP.search(b["text"])]
        res = translate_prose([b["text"] for b in blocks], lang)
        if font is None:
            ff = font_file(lang)
            font = pymupdf.Font(fontfile=ff) if ff else pymupdf.Font("helv")
        rgb = doctrans.page_rgb(page) if blocks else None
        items = []
        for b in blocks:
            s = res.get(b["text"])
            if not s:
                continue
            h, r = b["h"], b["rect"]
            pad = 0.3 * h
            # trên / dưới: không lấn quá nửa khoảng trống tới đoạn kề (khung hai đoạn sát nhau không chồng lên nhau)
            bottom = r.y1 + max(b["room"] - 0.25 * h, 0.1 * h)
            box = pymupdf.Rect(r.x0 - pad, r.y0 - min(pad, b["room_up"] / 2), r.x1 + pad,
                               min(r.y1 + pad, r.y1 + b["room"] / 2)) & page.rect & b["clip"]
            fs0 = h / doctrans.GLYPH
            fs, need = doctrans.fit(s, font, box.width, box.height, fs0)
            if fs < 0.85 * fs0 and b["room_x"] > 0:
                # tiêu đề, nhãn ngắn ("建築法規" -> "Quy định xây dựng"), đoạn trong cột hẹp cạnh chỗ trống: kéo dài
                # sang phải vừa đủ (tới chữ / đường kẻ bên cạnh), không bóp nhỏ chữ
                lines_fit = max(int(box.height // (0.85 * fs0 * doctrans.LINE)), 1)
                want = font.text_length(s, fontsize=0.85 * fs0) / lines_fit * 1.15 + 2 * pad
                box.x1 = min(box.x1 + b["room_x"], max(box.x1, box.x0 + want), page.rect.x1)
                fs, need = doctrans.fit(s, font, box.width, box.height, fs0)
            if fs < 0.85 * fs0 and bottom > box.y1 + 0.3 * fs0:
                # vẫn phải bóp chữ: xuống dòng vào chỗ trống bên dưới đoạn (tới đoạn / đường kẻ kế tiếp) – vừa đủ để
                # giữ cỡ chữ ≥ 85 %, không thì dùng hết chỗ trống
                _, need85 = doctrans.fit(s, font, box.width, box.height, fs0, lo=0.85)
                box.y1 = max(min(box.y0 + need85, bottom, page.rect.y1), box.y1)
                fs, need = doctrans.fit(s, font, box.width, box.height, fs0)
            if need > box.height:            # vẫn không vừa: chữ nhỏ hơn nữa, không đè lên chữ / ô bên cạnh
                fs, need = doctrans.fit(s, font, box.width, box.height, fs0, lo=0.3)
            items.append(dict(kind="para", text=b["text"], dst=s, view=box, fs=fs, h=h, n=len(b["lines"]),
                              bg=doctrans.background(box, rgb), angle=0.0))
        # đoạn văn cùng cỡ chữ gốc: bản dịch gần cùng cỡ (đoạn rộng chỗ không to hơn cỡ giữa của trang)
        body = [it for it in items if it["n"] >= 2]
        for it in body:
            same = sorted(o["fs"] for o in body if abs(o["h"] - it["h"]) <= 0.15 * it["h"])
            it["fs"] = min(it["fs"], same[len(same) // 2])
        return items, res, len(blocks)
    if use_ocr:
        ocr.attach(page, None, src)
    found = page_items(page)
    res = get(lang).translate_many([f["text"] for f in found])
    return [dict(f, kind="line", dst=res.get(f["text"])) for f in found if res.get(f["text"])], res, len(found)


def translated_pdf(src, pages: list[int], out, lang: str, use_ocr: bool = True, progress=None) -> dict:
    """Ghi PDF đã dịch: chép các trang `pages` của `src`; bản vẽ: mỗi dòng chữ Nhật được che bằng một ô vàng nhạt có
    bản dịch; trang tài liệu: mỗi đoạn văn được thay bằng bản dịch cả đoạn. Trả về {pages, lines, result}."""
    import pymupdf

    progress = progress or (lambda f, m: None)
    fontfile = font_file(lang)
    total = Result()
    n_lines = 0
    failed = []                                   # (trang, lỗi): trang giữ nguyên bản gốc, các trang khác vẫn dịch
    with pymupdf.open(src) as sdoc, pymupdf.open() as odoc:
        font = pymupdf.Font(fontfile=fontfile) if fontfile else pymupdf.Font("helv")
        for k, pno in enumerate(pages):
            progress(k / max(len(pages), 1), f"{Path(src).name}: {pno + 1}/{len(sdoc)}")
            try:
                items, res, _ = translate_page(sdoc[pno], lang, src, use_ocr, font)
            except Exception as exc:
                items, res = [], Result()
                failed.append((pno + 1, str(exc)))
            total.local += res.local
            total.online += res.online
            total.requests += res.requests
            total.error = total.error or res.error
            odoc.insert_pdf(sdoc, from_page=pno, to_page=pno)
            if not fontfile:
                for it in items:
                    it["dst"] = ascii_text(it["dst"])
            n_lines += len(items)
            if items:
                _overlay(odoc[-1], items, font, fontfile)
        odoc.subset_fonts()
        odoc.save(out, garbage=3, deflate=True)
    save_cache()
    return {"pages": len(pages), "lines": n_lines, "result": total, "failed": failed}


def _overlay(page, items: list[dict], font, fontfile: str | None):
    """Ghi bản dịch lên trang. Dòng bản vẽ: ô vàng nhạt phủ lên dòng chữ Nhật, bản dịch vừa trong ô. Đoạn văn: ô màu
    nền giấy che cả đoạn, bản dịch ngắt dòng trong khung đoạn.

    Chữ ghi qua bộ dàn chữ HTML của MuPDF (Story): chữ cần ghép dấu (Myanmar, Khmer, Hindi…) mới hiện đúng –
    insert_text ghi rời từng ký tự. Mọi dòng / đoạn của trang nằm trong một Story (mỗi mục một "trang" của Story),
    nên font chỉ nhúng một lần."""
    import pymupdf

    import doctrans
    shape = page.new_shape()
    paras, places = [], []
    derot = page.derotation_matrix
    for it in items:
        s = it["dst"]
        brk = ";page-break-before:always" if paras else ""
        if it["kind"] == "para":
            box = it["view"]
            fs = it["fs"]
            shape.draw_rect(box * derot)
            shape.finish(color=None, fill=it["bg"], width=0)
            paras.append(f'<p class="d" style="font-size:{fs:.3f}px;line-height:{fs * doctrans.LINE:.3f}px{brk}">'
                         f'{html.escape(s)}</p>')
            # khung đoạn (toạ độ trang đã xoay) -> toạ độ PDF chưa xoay
            places.append((box.width, box.height * 4, pymupdf.Matrix(1, 0, 0, 1, box.x0, box.y0) * derot))
            continue
        box = it["bbox"]
        a = it["angle"] + page.rotation                     # góc theo toạ độ PDF chưa xoay
        ar = math.radians(a)
        u = pymupdf.Point(math.cos(ar), -math.sin(ar))          # hướng dòng chữ (y hướng xuống)
        up = pymupdf.Point(-math.sin(ar), -math.cos(ar))        # hướng lên của nét chữ
        horizontal = abs(u.x) >= abs(u.y)
        along, across = (box.width, box.height) if horizontal else (box.height, box.width)
        fs = max(across * 0.78, 1.0)
        w = font.text_length(s, fontsize=fs)
        if w > along * 1.02:                                # bản dịch dài hơn chữ gốc: thu nhỏ, tối đa còn 55 %
            fs = max(fs * along / w, fs * 0.55)
            w = font.text_length(s, fontsize=fs)
        c = pymupdf.Point((box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2)
        half = max(w, along) / 2 + fs * 0.15
        ext = (pymupdf.Rect(c.x - half, box.y0, c.x + half, box.y1) if horizontal
               else pymupdf.Rect(box.x0, c.y - half, box.x1, c.y + half))
        shape.draw_rect(ext)
        shape.finish(color=(0.85, 0.65, 0.0), fill=(1.0, 0.96, 0.72), width=0.2, fill_opacity=0.92)
        paras.append(f'<p style="font-size:{fs:.3f}px;line-height:{fs * LINE:.3f}px{brk}">{html.escape(s)}</p>')
        width = 2 * half + 4 * fs                           # khung rộng hơn chữ: không bị ngắt dòng
        o = c - u * (width / 2) + up * (fs * LINE / 2)        # góc trên trái của dòng chữ
        places.append((width, fs * LINE * 4, pymupdf.Matrix(u.x, u.y, -up.x, -up.y, o.x, o.y)))
    shape.commit()
    face = f"@font-face {{font-family: T; src: url({Path(fontfile).name});}} " if fontfile else ""
    css = face + ("body, p {margin: 0; padding: 0} p {font-family: T; color: #0b3d91; text-align: center} "
                  "p.d {color: #111111; text-align: left}")
    story = pymupdf.Story("".join(paras), user_css=css,
                          archive=pymupdf.Archive(str(Path(fontfile).parent)) if fontfile else None)
    cb = page.cropbox
    buf = io.BytesIO()
    writer = pymupdf.DocumentWriter(buf)
    dev = writer.begin_page(pymupdf.Rect(0, 0, cb.width, cb.height))
    for width, height, m in places:
        more, _ = story.place(pymupdf.Rect(0, 0, width, height))
        story.draw(dev, m)
        if not more:
            break
    writer.end_page()
    writer.close()
    # ghép khi cả hai trang chưa xoay (chữ đã ở toạ độ chưa xoay): ghép trang xoay vào trang xoay thì MuPDF cắt
    # mất phần chữ ở một mép (trang scan xoay 270°: mất cả mấy hàng đầu)
    rot = page.rotation
    page.set_rotation(0)
    with pymupdf.open("pdf", buf.getvalue()) as tmp:
        page.show_pdf_page(page.rect, tmp, 0)
    page.set_rotation(rot)

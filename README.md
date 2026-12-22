# PDF → DXF / JWW Converter

Chuyển bản vẽ PDF dạng vector (xuất từ Jw_cad, AutoCAD, Revit…) sang **JWW** (file gốc của Jw_cad) hoặc **DXF**,
chuyển **JWW → DXF** và **DXF → JWW**.

## Cách dùng

**Nhấp đúp lối tắt `PDF to JWW`** (có icon, nằm cạnh file `.bat`; muốn có trên Desktop thì chọn
**Tệp → Tạo lối tắt trên Desktop**), hoặc `PDF to DXF.bat`. Mỗi lần mở, chương trình tự cập nhật PyMuPDF, ezdxf
và hai thư viện giao diện (`sv-ttk`: giao diện Windows 11 sáng/tối, `tkinterdnd2`: kéo thả) lên bản mới nhất –
không có mạng thì bỏ qua; thiếu hai thư viện giao diện thì vẫn chạy với giao diện cũ.

Thêm file: **kéo thả file/thư mục vào cửa sổ**, bấm **＋ File** / **＋ Thư mục**, hoặc **Tệp → Mở gần đây**.

Bố cục dành phần lớn cửa sổ cho **bản vẽ**: phần đầu chỉ một dòng, cột trái và cột ảnh trang hẹp; bấm **⛶ Mở rộng**
(F11) để ẩn hai cột này, bản vẽ chiếm cả cửa sổ. Cửa sổ gồm ba cột:

1. **Tệp và tuỳ chọn**
   - Bảng file (tên, loại, số trang đã chọn / tổng số trang).
   - Tuỳ chọn và nhật ký chung một ô bốn tab – chỉ có tuỳ chọn, các lệnh nằm ở menu: **Xuất** (định dạng, tỉ lệ, thư
     mục xuất, tên file theo khung tên, gộp trang), **Nhận dạng** (layer, gộp nét đứt, kích thước, hiệu chỉnh…),
     **Jw_cad** (線色 theo độ dày nét, JWW mẫu, font chữ) và **Nhật ký** (ít khi cần xem nên không chiếm chỗ; tên tab
     có dấu • khi có dòng mới, ⚠ khi có lỗi). Mọi tuỳ chọn (cả ngôn ngữ, giao diện tối và danh sách mở gần đây) được ghi nhớ cho lần sau
     (`%APPDATA%\PDF2JWW\settings.json`).
   - Nút **▶ Chuyển** ghi rõ sẽ chuyển gì, vd `Chuyển 29 trang PDF sang JWW`. Khi đang chạy nút thành **■ Dừng**
     (dừng sau trang đang chuyển).
   - **Mở thư mục** / **Mở bằng Jw_cad**: mở nơi lưu hoặc file JWW vừa chuyển. Trong tab **Nhật ký**, nhấp đúp tên file
     (gạch chân) để mở file đó. Cuối mỗi lượt có thời gian chạy; nếu bạn đang ở cửa sổ khác, nút trên thanh tác vụ
     nhấp nháy khi xong.
2. **Trang**: ảnh thu nhỏ mọi trang, ô đánh dấu để chọn trang, và **số + tên bản vẽ đọc từ khung tên** dưới mỗi ảnh
   (vd `構造14 2F梁伏図`). **Tất cả** / **Bỏ hết** để chọn nhanh.
3. **Xem trước**: bấm một ảnh thu nhỏ, hoặc ◀ ▶ / Page Up, Page Down để chuyển trang.
   Thanh trạng thái dưới cùng hiện **toạ độ con trỏ** trên giấy và kích thước thật (gốc ở góc trái dưới như CAD).
   Bốn chế độ xem (nút đang chọn có màu nhấn; phím 1–4):
   - **PDF**: trang gốc.
   - **Kết quả**: chuyển thử trang đó (vài giây) rồi vẽ lại đúng khung trang, kèm số liệu.
   - **Chồng hình**: trang gốc màu **xám**, kết quả màu **đỏ** phủ lên. Chỗ chỉ thấy xám là nét bị thiếu, đỏ lệch khỏi xám
     là nét bị sai vị trí. (Bản xem trước vẽ chữ bằng font của ezdxf nên chữ đỏ có thể ngắn hơn chữ gốc một chút;
     file JWW tính độ dài chữ riêng.)
   - **So sánh bản cũ** (lần đầu bấm thì hỏi file bản cũ; đổi bản cũ: **Công cụ → Chọn PDF bản cũ để so sánh…**): so
     trang đang xem với bản PDF trước khi sửa. Trang tương ứng trong bản cũ
     được tìm theo số + tên bản vẽ trong khung tên (rồi theo tên, cuối cùng theo số trang); hai trang được **tự căn**
     cho trùng nhau (in lệch vài mm vẫn được). **Đỏ** = chỉ bản đang xem có (mới thêm), **xanh** = chỉ bản cũ có
     (đã bỏ), **xám** = giống nhau. Thử với bản cũ dời lệch 7,3 pt: căn lại sai < 0,1 pt.
     Chỉ căn được độ dời; hai bản in khác khổ giấy / khác tỉ lệ in thì không so được.
   - Mọi chế độ đều phóng, kéo và đo được. Đổi qua lại giữa chúng thì giữ nguyên mức phóng và các số đo.
   - **Phóng to/thu nhỏ**: lăn chuột (giữ nguyên điểm dưới con trỏ), nút `+` / `−` / **Vừa trang**, hoặc phím + − F.
     Chỉ phần đang thấy được vẽ lại ở độ phân giải đúng mức phóng, nên phóng lớn vẫn nét.
   - **Di chuyển**: kéo chuột trái; khi đang đo thì kéo bằng chuột phải hoặc chuột giữa.
   - **📏 Đo** (phím M; chọn kiểu đo ở ô bên cạnh). Con trỏ tự bắt điểm trong 9 px, có ký hiệu và chữ bên cạnh:
     **tâm** đường tròn ○ (ưu tiên) → **đầu mút** □ hoặc **giao điểm** ✕ (cái nào gần hơn) → **trung điểm** △.
     Giao điểm bắt được cả khi hai nét chấm gạch (trục) cắt nhau đúng vào khe giữa hai gạch.
     Các số đo giữ lại trên hình cho tới khi chọn **Xoá số đo** (nút **📐 Số đo, tỉ lệ** cạnh ô kiểu đo, hoặc menu
     **Công cụ**); Esc huỷ phép đo dở.
     - **Khoảng cách**: bấm hai điểm → độ dài trên giấy (mm), độ dài thật theo tỉ lệ của trang, ΔX, ΔY và góc.
     - **Diện tích**: bấm lần lượt các góc, khép vùng bằng cách bấm lại điểm đầu, nhấp đúp hoặc Enter
       → diện tích thật (m²) và chu vi (mm). Backspace bỏ điểm vừa bấm.
     - **Góc**: bấm một điểm trên cạnh thứ nhất, đỉnh góc, rồi một điểm trên cạnh thứ hai.
     - **Lưu số đo ra Excel (CSV)…**: ghi mọi số đo của trang ra file CSV (mở bằng Excel).
   - **Tỉ lệ dùng khi đo và khi chuyển**: tỉ lệ đặt riêng cho trang > tỉ lệ chung nhập tay > tự nhận.
     - **Đặt tỉ lệ theo số đo…** (trong **📐 Số đo, tỉ lệ**): đo một đoạn đã biết chiều dài thật (vd khoảng cách hai
       trục), chọn lệnh này, nhập chiều dài thật.
       - Trang **chưa có tỉ lệ** → nhận tỉ lệ chuẩn gần nhất (lệch ≤ 5 %) kèm hệ số hiệu chỉnh (vd trang 12 của `まとめ`).
       - Trang **đã có tỉ lệ** (đặt tay hoặc ô tỉ lệ chung, vd 1/40 theo khung tên) → **giữ nguyên tỉ lệ đó**, phần lệch
         là **hệ số in** (PDF in thu nhỏ/phóng to). Ứng dụng hỏi có áp dụng hệ số này cho **mọi trang** của file không
         (một file thường in cùng một cách).
     - **Tỉ lệ riêng cho trang này…**: nhập 1:N riêng cho trang đang xem (để trống = bỏ), hoặc **nhiều trang một lần** theo khung tên:
       `1=40, 2-6=30, 7=5`. Ảnh thu nhỏ hiện `Trang 3 · 1/30 ×1.444` (tỉ lệ × hệ số in).
     - File JWW được phóng lại đúng kích thước thật, khổ giấy chọn theo phần bản vẽ chiếm (vd bản A2 in vừa A3 → JWW A2).
     Ví dụ trang 3 của `まとめ`: tâm trục X1 → X2 đo được 8.992 mm (bản vẽ ghi 9.000; PDF làm tròn toạ độ theo
     0,36 pt ≈ 25 mm thật ở 1/200).

- **▶ Chuyển** (Ctrl+Enter): chuyển mọi file trong danh sách, với PDF chỉ các trang đã đánh dấu.
  Mỗi trang ra một file riêng, trừ khi bật **Gộp các trang vào 1 file**. Tên file gồm số trang, rồi số và tên bản vẽ
  đọc từ khung tên (**Tên file theo khung tên**), vd `まとめ　_p3_構造14_2F梁伏図.jww`. Không đọc được khung tên thì
  chỉ là `まとめ　_p3.jww`. Chỉ chọn một trang của PDF nhiều trang vẫn ra tên có `_p3`, nên không ghi đè trang khác.
  Khi thêm cả thư mục, các file JWW/DXF đã chuyển (`tên.jww`, `tên_p3….jww` nằm cạnh `tên.pdf`) không bị lấy làm đầu vào.
- **Tệp → Chỉ chuyển trang đang xem**: chuyển riêng trang đang xem.
- Mỗi trang tự nhận tỉ lệ riêng, nên một PDF có cả trang 1/200 lẫn 1/50 vẫn đúng.

### Menu, phím tắt, giao diện

- **Ngôn ngữ / 言語 / Language**: nút **🌐** ở góc phải trên (danh sách Tiếng Việt / 日本語 / English), đổi ngay
  toàn bộ giao diện – menu, nút, tab, khung xem, phép đo, file CSV số đo, nhật ký và các thông báo của bộ chuyển đổi
  (tỉ lệ tự nhận, hiệu chỉnh…). Danh sách file, trang đã chọn và nhật ký được giữ nguyên; dòng nhật ký cũ giữ ngôn ngữ
  lúc ghi. Ngôn ngữ được nhớ cho lần mở sau. Tên file kết quả và nội dung bản vẽ không phụ thuộc ngôn ngữ. Dòng lệnh
  (`--cli`) luôn dùng tiếng Việt.
- **Thanh menu theo nhóm – mỗi lệnh nằm đúng một chỗ** (nút trên khung xem chỉ là lối tắt tới các lệnh hay dùng):
  - **Tệp**: thêm file / thư mục, mở gần đây, chuyển các trang đã chọn (Ctrl+Enter), chỉ chuyển trang đang xem, mở
    thư mục kết quả, mở file vừa chuyển bằng Jw_cad, tạo lối tắt trên Desktop.
  - **Xem**: chế độ xem (1–4), vừa trang, phóng, mở rộng khung bản vẽ (F11), chuyển trang, **giao diện tối** (thanh
    tiêu đề Windows đổi màu theo).
  - **PDF** (cũng là nút **✎ PDF** trên khung xem): sửa trang (Ctrl+E), ghi chú / ký hiệu / tô màu / chữ ký (Ctrl+G),
    trích trang đang tick, gộp file PDF thành 1 (Ctrl+M), tách file, đánh số trang, đóng dấu, giảm dung lượng, đặt /
    gỡ mật khẩu, xuất trang ra ảnh, bảng → Excel, **Dịch (Google Dịch)** – xem
    [Sửa file PDF](#sửa-file-pdf-sắp-xếp-trang-đánh-số-đóng-dấu-nén-tách-mật-khẩu) và
    [Dịch PDF bằng Google Dịch](#dịch-pdf-bằng-google-dịch).
  - **JWW**: **in JWW ra PDF hàng loạt** (Ctrl+P – xem [In JWW ra PDF hàng loạt](#in-jww-ra-pdf-hàng-loạt-ctrlp)),
    **gộp file JWW** (xem [Gộp nhiều file JWW](#gộp-nhiều-file-jww-thành-một-file)), **gói ảnh vào JWW**.
  - **Công cụ**: **tìm chữ** (Ctrl+F, cũng là nút **🔍 Tìm** – xem [Tìm chữ trong bản vẽ](#tìm-chữ-trong-bản-vẽ-ctrlf)),
    các kiểu đo, xoá / lưu số đo, đặt tỉ lệ (cũng là nút **📐 Số đo, tỉ lệ**), chọn bản cũ để so sánh.
  - **Trợ giúp**: mở README này, bảng phím tắt (F1), **kiểm tra cập nhật**, **tự động cập nhật** – xem
    [Cập nhật phiên bản mới](#cập-nhật-phiên-bản-mới), **gửi báo lỗi**, mở thư mục nhật ký lỗi – xem
    [Báo lỗi → sửa → cập nhật](#báo-lỗi--sửa--cập-nhật), giới thiệu (phiên bản các thư viện).
- Phím tắt: Ctrl+O thêm file, Ctrl+Shift+O thêm thư mục, Ctrl+Enter chuyển, Ctrl+E sửa trang PDF, Ctrl+G ghi chú lên
  trang PDF, Ctrl+M gộp PDF, Ctrl+P in JWW ra PDF hàng loạt, Ctrl+F tìm chữ (F3 / Shift+F3 chỗ sau / trước), Page
  Up/Down đổi trang, F vừa trang,
  \+ / − phóng, M bật/tắt đo, 1–4 chế độ xem, F11 mở rộng khung bản vẽ, F1 xem đủ.
- Icon: `app.ico` / `app.png` (vẽ bằng `python icon.py`) – tờ bản vẽ có lưới trục, nhãn cam "JW". Cửa sổ và thanh tác vụ
  dùng icon này (không phải icon của Python); chữ nét trên màn hình độ phân giải cao.

## Xử lý khi chuyển PDF

| Tuỳ chọn (mặc định bật) | Làm gì |
|---|---|
| **Tỉ lệ `tự động`** | Đọc tỉ lệ ghi trên bản vẽ (`S＝1/200`, `SCALE 1:100`, `縮尺 1/50`). Không có thì đoán tỉ lệ chuẩn từ số đo kích thước. |
| **Hiệu chỉnh độ dài** | So số ghi trên đường kích thước (vd `29,000`) với độ dài đo được. Nếu PDF bị in lệch tỉ lệ (vd in "vừa trang" 97 %) thì nhân lại cho đúng. Chỉ hiệu chỉnh khi lệch từ 0,1 % trở lên, vì mỗi kích thước có nhiễu ~0,1–0,4 % do PDF làm tròn toạ độ (bước 0,042 mm). |
| **Gộp gạch thành nét đứt** | Chuỗi gạch đều nhau trên cùng một đường → **một** nét có kiểu nét: 点線 (Jw_cad 2–4), 一点鎖 (5–6), 二点鎖 (7–8); trong DXF là linetype `PDF_JWn_…`. Đoạn thẳng nối liền nhau cũng được gộp. Nét đậm (nhiều nét song song cách nhau 0,042 mm) được giữ riêng. |
| **Nhận kích thước (寸法)** | Tìm số đo nằm trên một đường song song có độ dài khớp số đo, kể cả kích thước nối tiếp dùng chung một đường dài (chia theo chấm và đường dóng). DXF R2000+: thay bằng đối tượng **DIMENSION** (chấm/gạch chéo ở hai đầu, giữ nguyên chữ như `29,000`). JWW: đường, chấm và chữ được gắn thuộc tính 寸法 của Jw_cad. |
| **Layer theo loại nét** | 通り芯 (nét chấm gạch + bóng trục), 一般線, 破線, 寸法, 文字, ソリッド. Trong JWW nằm ở layer 0, 1, 2, 6, 7, B của nhóm 0. **Khung bản vẽ** → 図面枠, **khung tên** → タイトル, nằm ở layer 1-0 và 1-4 của nhóm 1 「図枠関連」 – đúng chỗ trong các bản vẽ Jw_cad của bạn. Màu nét vẫn giữ nguyên. Chọn **theo màu** để quay lại cách cũ (mỗi màu một layer). |
| **Gộp chữ bị cắt rời** | Nối các mẩu chữ sát nhau (khe ≤ 0,15 cỡ chữ, không có dấu cách). Chữ Hán/kana đơn lẻ xếp từ trên xuống → một MTEXT dọc (chỉ DXF R2000+). |
| *(luôn bật)* **Chữ vẽ hai lần** | Một số PDF (vd xuất từ **DocuWorks**) vẽ mỗi chữ hai lần: chữ thật + hình nét chữ chồng lên, mang màu thật. Hình nét chữ nằm trong khung chữ bị bỏ, chữ thật được giữ và lấy màu của hình nét chữ (chữ đỏ vẫn đỏ). |
| **Nhận chữ từ nét (OCR)** | Trang mà chữ đã bị in thành nét vẽ (vd PDF in qua CubePDF: 0 ký tự chữ, hàng chục nghìn nét ngắn) được đọc lại bằng **OCR có sẵn của Windows** (tiếng Nhật). Xem mục *PDF chữ đã thành nét* bên dưới. |
| *(luôn bật)* **Toạ độ thô** | Bước làm tròn toạ độ của mỗi trang được đo tự động (0,12 pt với PDF in 600 dpi; 0,36 pt với DocuWorks ~200 dpi). Dung sai nhận đường tròn tăng theo, nên đường tròn vẽ bằng hàng trăm bậc thang vẫn thành CIRCLE/ARC. |

Đã kiểm tra trên 9 PDF trong `PDF test`:

- Tỉ lệ nhận đúng: 1/200 cho 軸組図, 1/50 cho 架構詳細.
- Gộp nét: số nét giảm mạnh (構造20: 4.908 → 1.270 nét liền + 217 nét đứt); mọi đoạn trước khi gộp đều nằm trên
  nét đã gộp, không nét nào bị kéo dài.
- Kích thước: 17–55 kích thước mỗi bản vẽ; số đo của DIMENSION khớp chữ ghi trong vòng 5 mm thật.
- Hiệu chỉnh: với PDF thu nhỏ còn 99,5 % và 97 %, hệ số tìm được sai dưới 0,02 %. Với 9 PDF gốc thì không hiệu chỉnh.
- DXF R12, R2000 và R2010 đều qua bước kiểm tra (audit) của ezdxf, 0 lỗi.

## Chọn định dạng xuất

| Xuất ra | Dùng cho | Ghi chú |
|---|---|---|
| **JWW (Jw_cad)** (mặc định) | Jw_cad | File gốc Jw_cad (định dạng Ver.7.00). Khổ giấy A0–A4 theo trang PDF, tỉ lệ ghi vào nhóm layer, toạ độ là mm trên giấy. |
| **DXF R2000 – thông dụng nhất** | mọi CAD: AutoCAD 2000 trở lên, BricsCAD, IJCAD, DraftSight, LibreCAD, Illustrator… **và cả Jw_cad** | Chữ Nhật lưu Shift-JIS (`$DWGCODEPAGE` = ANSI_932). Có polyline, DIMENSION, độ dày nét, ảnh nền; tô đặc tam giác/tứ giác là SOLID (Jw_cad hiện được), hình phức tạp là HATCH. Màu chỉ có 255 màu ACI. **Mặc định khi xuất DXF** (cả dòng lệnh, cả JWW → DXF). |
| DXF R12 (Jw_cad) | Jw_cad, CAD rất cũ | Chữ lưu Shift-JIS. Chỉ có LINE / CIRCLE / ARC / TEXT / SOLID. |
| DXF R2004 | như R2000 | Thêm màu thật (RGB); Jw_cad vẫn đọc đúng. |
| DXF R2007 trở lên (UTF-8) | AutoCAD bản mới | Chữ UTF-8: **Jw_cad đọc chữ Nhật bị lỗi font**. |

Đã thử mở cùng một bản vẽ xuất ra R12 / R2000 / R2004 / R2010 bằng chính Jw_cad 8.25: R12, R2000, R2004 hiện đúng hoàn
toàn (chữ Nhật, cỡ chữ, cung, elip); R2010 chữ Nhật lỗi font. Ký tự không có trong Shift-JIS (chữ Việt có dấu) được ghi
thành mã `\U+XXXX` (cách chuẩn của AutoCAD) trong DXF R2000/R2004; không lưu được trong JWW hay DXF R12.

**Kiểu nét trong DXF** (PDF → DXF): nét đứt / chấm gạch đã gộp được ghi bằng **đúng tên và mẫu nét chuẩn của Jw_cad**
(`DASHED1–3` 点線, `CENTER1–2` 一点鎖, `PHANTOM1–2` 二点鎖 – như Jw_cad tự xuất DXF) với `$LTSCALE` = tỉ lệ bản vẽ.
Trước đây mẫu nét đo từ PDF được ghi nguyên (`PDF_JWn_k`): Jw_cad có khi đọc các mẫu đó thành **ランダム線 lượn sóng**
(gặp ở đường trục và cao độ của 構造20 軸組図); nay hiện đúng 一点鎖 trong Jw_cad, AutoCAD cũng hiểu.
Nét đứt mà PDF vẽ bằng mẫu gạch có sẵn (dash array – thay vì từng gạch rời) cũng được xếp vào kiểu nét Jw_cad gần nhất
(trước đây là mẫu `PDF_DASHn` tự đặt, Jw_cad đọc thành lượn sóng); trong JWW thành đúng 一点鎖 / 二点鎖 thay vì 点線.

### Chi tiết file JWW

- **Ảnh gói trong file (画像同梱)** – đo trên file Jw_cad 8.25a tự gói ([画像編集] → [画像同梱] → lưu): sau danh sách khối
  là `DWORD` số ảnh, rồi mỗi ảnh: tên (CString, `<tên>.bmp.gz`), `DWORD` cỡ, dữ liệu gzip của một file BMP 24 bit. Chữ ảnh
  trong bản vẽ: `^@BM%temp%<tên>.bmp,rộng,cao[,…]` – khi mở file, Jw_cad giải nén ảnh vào thư mục tạm của nó. App đặt tên
  ảnh theo nội dung (`PDF2JWW_<băm>.bmp`): ảnh giống nhau dùng chung, gộp nhiều file không trùng tên. Khi lưu, Jw_cad 8
  tự thêm tham số sau rộng / cao (`,0,0,1,0,255,255,255`); app đọc được cả hai dạng. Gộp JWW giữ ảnh gói của mọi file;
  xem trước và chuyển JWW → DXF lấy ảnh từ chính file.

- Màu: màu khác đen → màu SXF gần nhất (102 đỏ, 113 xanh nhạt…); vùng tô giữ đúng màu RGB.
- **Vùng tô cong / nhiều cạnh** (ô nền bo góc, logo, mũi tên, chữ vẽ bằng nét…): JWW chỉ có ソリッド 3–4 đỉnh, nên
  đường cong được làm phẳng rồi cắt thành tam giác, giữ đúng phần khoét (khung viền, chữ O…) theo quy tắc chẵn–lẻ.
  Trước đây các vùng tô này bị bỏ hẳn (vd ô nền cam "つり荷の荷姿は?" trong catalog).
- **Ký hiệu ngoài Shift-JIS** (bảng mã của Jw_cad) đổi sang ký tự gần nhất thay vì "?": ▶ ► ▷ → ＞, ◀ → ＜, ➡ → →,
  • → ・, ✓ → レ, ✕ → ×, — → ―, µ → μ…
- **Khổ giấy** là khổ nhỏ nhất chứa trọn trang: khổ giấy Jw_cad luôn nằm ngang, nên trang A4 dọc nhận khung A3 (khung
  A4 ngang để bản vẽ thò ra ngoài 43 mm ở cả trên lẫn dưới).
- **Nét đen theo độ dày** (ô **線色 mảnh→dày**, mặc định `2,4,6`): các độ dày nét chiếm ≥ 1 % số nét của trang được
  xếp từ mảnh tới dày; nhóm mảnh nhất → 線色2, nhóm kế → 線色4, rồi 線色6 (thừa nhóm thì dồn vào số cuối).
  Như vậy khi in từ Jw_cad, nét dày/mảnh theo đúng bảng độ dày nét in của bạn. Vd PDF Jw_cad in 600 dpi có nét
  0,127 mm và 0,169 mm → 線色2 và 線色4. Nhập `2` để mọi nét đen là 線色2 như trước.
  PDF của DocuWorks chỉ còn một độ dày (0,085 mm) nên mọi nét đen là 線色2.
- Chữ dùng font ＭＳ ゴシック. **Cỡ chữ ghi trong file = cỡ font (em) của chữ trong PDF**: Jw_cad vẽ chữ đúng cỡ ghi
  trong file, ký tự toàn góc rộng đúng 文字幅; điểm gốc chữ là góc trái dưới ô chữ, đường chân chữ cao hơn gốc
  0,135 × cỡ chữ. Đã đo trực tiếp trên Jw_cad 8.25a (chuyển PDF thử → JWW → mở bằng Jw_cad, so khung từng dòng chữ:
  rộng và cao khớp PDF ×1,00, lệch ≤ 0,2 mm; chữ xoay 90°/180°/270°/30° trùng khít). Bản trước ghi cỡ chữ = cỡ font
  × 0,68 nên chữ trong Jw_cad chỉ bằng 2/3 chữ của PDF – file JWW chuyển bằng bản cũ nên chuyển lại.
- **ソリッド (tô đặc)**: Jw_cad nối 4 điểm theo đúng thứ tự lưu trong file, nên app lưu 4 điểm đi quanh viền (như các
  file mẫu của Jw_cad). Bản trước lưu theo thứ tự 1-4-2-3 của tài liệu jwwlib nên ô tô chữ nhật hiện thành **hình nơ**
  (hai tam giác chạm đỉnh) trong Jw_cad – file JWW có ô tô đặc chuyển bằng bản cũ nên chuyển lại.
- **Chữ nghiêng** (góc bất kỳ): độ dài dòng chữ tính đúng theo hướng chữ (trước đây chữ nghiêng 30° dài ra ~10 %).
- **PDF xuất từ Excel** căn chữ bằng cả dãy dấu cách, mỗi dấu cách rộng bằng một chữ Hán; Jw_cad tính dấu cách nửa ô
  nên chữ bị kéo giãn, lệch khỏi ô (tới 25 mm). Dấu cách đầu / cuối được bỏ (điểm gốc đặt ở chữ thật đầu tiên), chỗ có
  từ 2 dấu cách liền thì tách thành các chữ riêng – mỗi chữ đúng chỗ như PDF (chữ của hai ô bảng nằm chung một dòng
  cũng được tách).
- **Ảnh dán trong PDF** (bản chỉ dẫn kỹ thuật scan, bản vẽ tham khảo của hãng, catalog…) được vẽ lại từ bản sao
  của trang đã xoá chữ và nét (chỉ còn ảnh), nên giống hệt PDF: mặt nạ 1 bit của bản scan (chữ đen, con dấu đỏ đúng
  màu), ảnh tràn ra ngoài trang / bị cắt khuôn (chỉ phần nhìn thấy), ảnh chồng lên nhau (nền màu + lớp chữ của catalog:
  ghép thành một ảnh). Ảnh trắng trơn, ảnh bị che hẳn: bỏ. 200 dpi theo cỡ trên giấy, đứng như trang đang xem.
  **JWW: ảnh gói ngay trong file** (như [画像同梱] của Jw_cad) – mang file sang máy khác không cần file ảnh, không còn
  file BMP rời. Ảnh ở layer **画像** (0-C). DXF R2000+: đối tượng IMAGE với file PNG cạnh file DXF; DXF R12 không chứa
  được ảnh (nhật ký báo). Tắt bằng ô **Xuất ảnh dán trong PDF** (tab Nhận dạng) hoặc `--no-images`.
- **Gói ảnh vào JWW** (menu **JWW**, hoặc `--cli --embed-images <file / thư mục JWW>`): file JWW có sẵn đang trỏ tới
  file ảnh bên ngoài (`^@BMC:\...\ảnh.bmp` – file chuyển bằng bản cũ của app, hoặc ảnh chèn bằng Jw_cad mà chưa
  同梱) được gói ảnh vào chính file đó, ghi đè file JWW (ghi qua file tạm, đọc lại kiểm tra mới thay; hình vẽ giữ
  nguyên từng byte, chỉ chữ ảnh đổi sang `%temp%…`); file ảnh gốc để nguyên. Ảnh BMP / JPG / PNG… đều được, đường dẫn
  tương đối tính từ thư mục file JWW. File JWW dạng cũ (trước Ver.7) Jw_cad không gói ảnh được: báo trong nhật ký.
  Đã dùng cho 106 file trong `PDF test` (309 ảnh) – mở từ thư mục không có file BMP nào, Jw_cad vẫn hiện đủ ảnh.
- Header (thiết lập màu, nét, in…) lấy từ `jww_template.jww`, một file do Jw_cad 8.25 lưu.
- **JWW mẫu**: chọn một file JWW của bạn thì file xuất ra dùng thiết lập của file đó (tên layer, màu và độ dày nét in,
  bảng màu SXF…). Hình, khối và ảnh trong file mẫu không được chép; layer đang ẩn/khoá trong file mẫu được bật lại để
  hình xuất ra không bị khuất. Layer mà chương trình dùng (通り芯, 寸法, 文字…) vẫn mang tên của chương trình.
  Áp dụng cho cả PDF → JWW và DXF → JWW.

## JWW → DXF

File `.jww` trong danh sách luôn được xuất ra **DXF** (ô "Xuất ra" là JWW thì dùng **DXF R2000** – thông dụng nhất):

- Toạ độ theo **kích thước thật** (mm): toạ độ × tỉ lệ của nhóm layer chứa đối tượng. Ô "Tỉ lệ" không áp dụng.
- Layer đặt tên `nhóm-layer` (vd `0-8`), kèm tên layer nếu có (DXF R2000 trở lên).
- Màu nét 1–9 → màu ACI như Jw_cad tự xuất; màu SXF và màu RGB của ソリッド → màu ACI gần nhất, thêm màu thật từ R2004.
- Kiểu nét: **đúng tên và mẫu nét Jw_cad tự xuất** (lấy từ `C:\JWW\DXF_HDR.DAT`): 点線1–3 → `DASHED1–3`,
  一点鎖1–2 → `CENTER1–2`, 二点鎖1–2 → `PHANTOM1–2`, 補助線種 → `DOT`, ランダム線1–5 → `RAND1–5`,
  倍長線種 → `LONG1–5`; mẫu nét tính theo mm trên giấy và `$LTSCALE` = tỉ lệ bản vẽ (các nhóm layer khác tỉ lệ thì
  nhân riêng từng đối tượng). Kiểu nét SXF → `JW_SXFnn`. Đọc lại DXF này (DXF → JWW) thì ra đúng kiểu nét ban đầu:
  đã thử đi rồi về JWW → DXF R2010 → JWW với 73 file (14 file mẫu của Jw_cad + 59 file thật) – kiểu nét và màu
  của từng nét / cung giống hệt bản đầu; 146 file DXF (R2010 và R12) đều qua kiểm tra `audit` của ezdxf.
- 線→LINE, 円・円弧→CIRCLE/ARC, 楕円→ELLIPSE, 点→POINT, 文字→TEXT, ソリッド→SOLID, 寸法→LINE + TEXT.
  Điểm tạm (仮点), các dòng thiết lập máy in mà Jw_cad 8 cất trong file và chữ điều khiển ảnh (`^@BM…`) bị bỏ qua;
  mã định dạng trong chữ (`^u` chỉ số trên, `^w` chữ trong vòng, `^$3` đổi màu…) được bỏ, giữ chữ: `mm^u2` → `mm2`.

Đã thử với 123 file JWW trên máy (Jw_cad 3.51–7.00): tất cả đều chuyển được sang DXF R2010 và R12.
Khối (ブロック) làm theo mô tả định dạng nhưng chưa kiểm chứng, vì chưa có file mẫu nào chứa khối.

## Xem file JWW / DXF

Chọn một file `.jww` (hoặc `.dxf`) trong danh sách là khung xem hiện bản vẽ **như màn hình Jw_cad** (nền trắng), trong
khoảng 0,1–1 giây (file 25.000 hình: 0,8 giây – nét, đường tròn ghi thẳng thành lệnh vẽ PDF):

- Trang xem đúng **khổ giấy** của file (A0–A4, 2A…; gốc toạ độ ở tâm tờ giấy như Jw_cad). Hình vẽ tràn ra ngoài khổ
  giấy thì trang được nới ra và viền giấy vẽ nét đứt xám.
- **Màu bút lấy từ chính file** (bảng màu bút 1–9, màu SXF, màu RGB của ソリッド); kiểu nét đứt theo mẫu Jw_cad;
  cung, elip, điểm, ソリッド, kích thước (寸法図形), khối; chữ font ＭＳ ゴシック đúng khung chữ của Jw_cad
  (cỡ ghi trong file là cỡ font, gốc ở đáy ô chữ, ký tự 1 byte rộng nửa ô, chữ xoay – đo trên Jw_cad); nét phụ
  (補助線, màu 9) màu xám nhạt; ảnh chèn (`^@BM…`) vẽ đúng ảnh nếu tìm thấy file, không thì khung nét đứt.
- **Layer / nhóm layer đang ẩn** trong file thì không vẽ (dòng dưới khung xem ghi số hình bị ẩn). Điểm tạm không vẽ.
- Phóng, kéo, **đo** khoảng cách / diện tích / góc có bắt điểm như trang PDF; tỉ lệ đo lấy theo nhóm layer có nhiều
  hình nhất của file (ghi "theo file JWW").
- File `.dxf` được đổi sang JWW (như khi chuyển) rồi vẽ, nên thấy trước bản JWW sẽ ra sao trong Jw_cad.

**▣ Xem bằng Jw_cad** (nút ở hàng công cụ của khung xem, nhớ lựa chọn cho lần sau): file JWW / DXF được mở bằng
**chính Jw_cad** (`Jw_win.exe` theo liên kết file `.jww` của Windows, không có thì `C:\JWW\Jw_win.exe`) và cửa sổ Jw_cad
được gắn vào khung xem – thấy đúng như Jw_cad, dùng được chuột, phím tắt và các nút của Jw_cad (cửa sổ con không có
thanh menu). Jw_cad không có lệnh vẽ ra ảnh hay chạy ngầm (chỉ có tuỳ chọn khởi động mở file / vị trí xem / layer),
nên đây là cách dùng chính Jw_cad để xem. Đổi file thì Jw_cad mở file mới; bỏ chọn ▣, chọn file PDF hay thoát chương
trình thì cửa sổ Jw_cad được trả về vị trí / cỡ cũ rồi đóng (có sửa chưa lưu thì Jw_cad hỏi lưu như bình thường).
Jw_cad đang mở sẵn của bạn không bị đụng tới. Máy không có Jw_cad thì nút bị mờ, vẫn xem bằng khung xem của chương trình.

Nút chạy ghi rõ hướng chuyển: `PDF → JWW/DXF`, `JWW → DXF`, `DXF → JWW`.

## Jw_cad hoạt động thế nào (phân tích `C:\JWW`)

- `Jw_win.exe` 8.25a (2022); file `.jww` là dữ liệu tuần tự MFC CArchive: header (khổ giấy, 16 nhóm layer × 16
  layer với trạng thái ẩn/hiện/khoá và tỉ lệ riêng từng nhóm, tên layer, bảng màu/độ dày bút màn hình và máy in,
  màu SXF), rồi danh sách hình (線 CDataSen, 円弧 CDataEnko, 点 CDataTen, 文字 CDataMoji, ソリッド CDataSolid,
  寸法 CDataSunpou, ブロック CDataBlock), định nghĩa khối, và từ bản 7.00 là ảnh nhúng. Toạ độ là **mm trên giấy**,
  kích thước thật = toạ độ × tỉ lệ của nhóm layer. Cả 59 file JWW thật trên máy (bản 3.51 và 7.00) và 14 file mẫu
  trong `C:\JWW` đều đọc được.
- `JWW_WIN.JWF`: thiết lập môi trường của bạn – màu bút màn hình (`LCOLLOR_1–8`, nền đen), màu và độ dày bút in
  (`PCOLLOR`), mẫu nét (`LTYPE_02–09`), cỡ 10 loại chữ (`MWIDE/MHIGH`), tên layer mặc định (`LAYNAM_0–F`: nhóm 1
  図枠関連, nhóm F 図面枠…). Màu bút cũng được lưu trong từng file JWW nên khung xem dùng màu của file.
- `DXF_HDR.DAT`: bảng kiểu nét Jw_cad ghi vào DXF khi xuất (DASHED1…DOT, RAND1–5, LONG1–5) – nay dùng cho JWW → DXF.
- `*.BAT` + `JWW_SMPL.EXE`, `ZAHYOU.EXE`…: **外部変形** – Jw_cad ghi hình đang chọn ra `JWC_TEMP.TXT` (dạng chữ:
  `lg/ly` nhóm/layer, `lc/lt` màu/kiểu nét, dòng 4 số là 線, `ci` 円, `ch` 文字, `sl` ソリッド…), chạy chương trình
  ngoài, rồi đọc lại `JWC_TEMP.TXT`.
- Chữ trong Jw_cad có mã điều khiển: `^@BM…` là ảnh chèn, `^u ^d ^w ^o ^b` chữ đặc biệt, `^! ^/ ^$1–9` kiểu chữ /
  màu, `%f &F =F %SS`… chữ nhúng tên file / ngày in / tỉ lệ khi in.

## DXF → JWW

File `.dxf` trong danh sách được xuất ra **JWW**:

- Đơn vị theo `$INSUNITS` (mm, cm, m, inch…). Ô **Tỉ lệ** = 1:N của bản JWW; để `tự động` thì chọn tỉ lệ chuẩn nhỏ nhất
  để bản vẽ vừa khổ A3 (khổ to hơn nếu tỉ lệ nhập tay không vừa A3). Bản vẽ được đặt vào giữa tờ giấy.
- Khối (INSERT), DIMENSION, LEADER, polyline (kể cả cung bulge), SPLINE được tách thành nét/cung/chữ.
  HATCH tô đặc → các ソリッド tam giác; HATCH mẫu → các nét của mẫu. Layer DEFPOINTS bị bỏ qua.
- Mỗi layer DXF thành một layer Jw_cad (16 layer mỗi nhóm, tối đa 256), giữ tên.
- Màu ACI → màu nét Jw_cad; màu thật → màu SXF gần nhất. Linetype DASHED/HIDDEN/CENTER/PHANTOM… → 点線/一点鎖/二点鎖;
  tên kiểu nét của Jw_cad (DASHED1–3, CENTER1–2, PHANTOM1–2) → đúng 点線1–3 / 一点鎖1–2 / 二点鎖1–2.

Thử đi rồi về JWW → DXF → JWW trên 3 bản vẽ Jw_cad thật (敷地図, Test2, 伏図0004): đúng số đối tượng từng loại,
đầu mút đường thẳng, cỡ chữ và màu giống hệt bản đầu. 39/40 file JWW lấy ngẫu nhiên chạy hết vòng không lỗi
(file còn lại là bản 2.30 quá cũ).

## Gộp nhiều file JWW thành một file

**JWW → Gộp file JWW…**: gộp các file JWW đang chọn trong danh sách (giữ Ctrl / Shift để chọn nhiều; chọn
dưới 2 file thì gộp mọi file JWW trong danh sách) thành một file JWW để sửa chung – vd cả bộ 軸組図 1–4 trong một
file. File gộp được thêm vào danh sách và hiện ngay ở khung xem; **Mở bằng Jw_cad** để sửa.

- **Mỗi bản vẽ một ô**, xếp lưới trái → phải, trên → dưới theo thứ tự trong danh sách, không chồng lên nhau; khổ giấy tự
  chọn nhỏ nhất cho vừa (4 tờ A3 → A1, 5 file Test của Jw_cad → 3A). Hình vẽ nằm ngoài khổ giấy của file gốc vẫn được
  tính vào ô của file đó.
- **Giữ nguyên tỉ lệ, nhóm layer (レイヤグループ), layer**, tên layer, trạng thái hiện / ẩn: toạ độ JWW là mm trên giấy,
  nên dời bản vẽ không đổi kích thước thật. Bản vẽ cùng dự án dùng chung quy ước nhóm (0: bản vẽ, 1: khung tên…) thì
  vẫn chung nhóm. Mỗi nhóm layer của Jw_cad chỉ có một tỉ lệ, nên nhóm đã có bản vẽ tỉ lệ khác thì chuyển sang nhóm
  trống (nhật ký ghi rõ): gộp 基礎リスト 1/40 + RF梁伏図 1/200 + 架構詳細 1/50 + 鉄骨部材リスト 1/1 → nhóm 0–1 (1/40),
  2–3 (1/200), 4–5 (1/50), 6–7 (1/1).
- Khối (ブロック) và số nhóm đường cong được đánh số lại cho khỏi lẫn giữa các file; kích thước (寸法図形) của file
  JWW cũ được ghi theo phiên bản mới. Màu bút, cài đặt lấy từ file có phiên bản JWW mới nhất (ưu tiên file đầu).
- Bỏ các dòng cài đặt máy in mà Jw_cad 8 cất trong file ("Printer_PaperSize = …") vì khổ giấy đã đổi. Ảnh gắn trong
  file (同梱) chỉ giữ của file đầu – nhật ký báo nếu file khác có ảnh.

Đã thử trên bản vẽ thật (một bộ bản vẽ kết cấu thép, ver 351 và 700) và các file mẫu của Jw_cad (ver 600): không mất đối tượng nào
(trừ dòng cài đặt máy in); mở bằng Jw_cad 8.25 đúng khổ A-1, đúng tỉ lệ từng nhóm.

## In JWW ra PDF hàng loạt (Ctrl+P)

**JWW → In JWW ra PDF (hàng loạt)…** (Ctrl+P): in
nhiều file JWW ra PDF một lần, không cần mở Jw_cad và chỉnh khung in từng bản vẽ. Hộp thoại lấy các file JWW đang chọn
trong danh sách (chọn dưới 2 file: mọi file JWW); thêm file / thư mục, bỏ ra, kéo thả hoặc ▲ ▼ để đổi thứ tự trang.

- **Tự khớp bản vẽ**: chương trình tự nhận **khung bản vẽ (図枠)** trong file – hình chữ nhật kẻ bằng 4 nét, cỡ từ 30 %
  tới vừa khổ giấy của file, không có nét nào cắt ngang mép khung. Một file chứa nhiều bản vẽ xếp cạnh nhau (vd
  `軸組図.jww`: 8 khung A1 trên 2 hàng) ra **mỗi khung một trang**, đánh số theo thứ tự đọc (hàng trên xuống, trái sang
  phải). File chỉ có một khung thì in **cả tờ giấy của file** như Jw_cad (khung tên sát mép không bị cắt); hình tràn ra
  ngoài tờ giấy thì thu **cả bản vẽ vào một trang**. Khung hình chữ nhật giả (nét 胴縁 dài chạy suốt bản vẽ tạo thành
  ô) bị loại vì có nét cắt ngang mép. Khung kẻ bằng 2–3 nét song song sát nhau (viền đôi / ba, cách 0,1–0,2 mm, vd
  `継手リスト.jww`: 2 khung A1 → 2 trang A1 100 %) vẫn nhận đúng (thử trên 1.300 file JWW: chỉ 7 file đổi kết quả, đều
  từ "cả bản vẽ một trang" sang đúng khung / tờ giấy).
- **Đúng khổ giấy, đúng tỉ lệ**: khung vào giữa trang; khổ "Theo file JWW" thì A1 in ra A1 100 %; chọn khổ khác thì thu /
  phóng theo tỉ lệ khổ giấy như Jw_cad (A1 → A3 50 %, A2 → A3 71 %…). **Phóng vừa khít trang**: bỏ tỉ lệ chuẩn, phóng
  vừa trang (lề 5 mm). Nét giữ độ dày như Jw_cad in thu nhỏ (không mảnh đi theo tỉ lệ); độ dày lấy từ bảng bút in
  (プリンタ出力) trong file, mảnh nhất 0,09 mm.
- **Như in từ Jw_cad**: layer / nhóm layer ẩn, nét phụ (補助線 màu 9, kiểu nét 9), điểm tạm không in; hình chạm mép vùng
  in bị cắt ở mép. **Màu in**: **Đen trắng** (mặc định, như Jw_cad) hoặc **Màu** – màu lấy theo bảng **màu bút in
  (プリンタ出力)** trong file như Jw_cad in màu (bút 2 đen, 1 xanh lơ, 3 xanh lá, 4 vàng, 5 tím, 6 xanh dương, 7 xanh
  rêu, 8 đỏ – không phải màu màn hình: màn hình nền đen có bút 2 màu trắng); màu SXF / màu RGB tuỳ ý giữ nguyên, vùng tô
  (ソリッド) và ảnh giữ màu.
- **Bút in theo file môi trường Jw_cad (JWF)** – "cá nhân hoá" như Jw_cad mà không phải mở từng file bằng Jw_cad rồi
  lưu lại: mục **Bút in (JWF)** chọn một file `*.JWF`; màu bút in, độ dày nét in và điểm thực (`PCOLLOR_1`–`8`, đơn vị
  theo `S_COMM_2` – chấm máy in 600 dpi hoặc 1/N mm) lấy theo JWF thay bảng bút in lưu trong từng file JWW.
  **`CHECK(白赤4）.JWF` được tích hợp sẵn trong phần mềm và là mặc định** (không cần có file JWF): mọi bút 2 chấm
  (0,08 mm), điểm thực bán kính 0,2–0,5 mm – nét hình mảnh đều, chữ nổi rõ; in 249 file theo nó cho kết quả giống hệt mở
  từng file bằng Jw_cad với JWF đó rồi in. Danh sách còn có các JWF đặt cạnh file JWW (cùng thư mục hoặc thư mục con
  `JWF`; lần đầu có thì tự chọn), JWF của Jw_cad (`C:\JWW`) và "Chọn file JWF khác…"; "Theo từng file JWW" = in theo bảng
  bút in lưu trong file. Lựa chọn được nhớ cho lần sau.
- **Xem trước phóng / thu được**: chọn một file là thấy bản vẽ với chữ, nét, màu đúng như khi in. **Toàn bản vẽ**: cả
  bản vẽ với các vùng in đánh số (khung đang chọn tô đậm); **Trang in**: từng trang PDF đúng như sẽ ra (khổ, tỉ lệ, màu),
  ◀ ▶ để chuyển trang. **Lăn chuột** để phóng / thu quanh con trỏ (tới 3000 %), **kéo chuột** để di chuyển, nút
  **− / + / Vừa khung**, **nhấp đúp** để vừa khung, **nhấp đúp vào khung đánh số** để xem trang in của khung đó. Hình
  vẽ lại sắc nét ở mọi mức phóng (chỉ vẽ phần đang thấy). Phóng to hộp thoại thì khung xem cũng to ra. Đổi màu / khổ
  vẫn giữ mức phóng đang xem. Cột **Bản vẽ** / **Khổ → PDF** ghi số trang và khổ, tỉ lệ in của từng file. Hình nằm
  ngoài vùng in được báo (chọn vùng in "Cả bản vẽ trên 1 trang" để in hết). **Vùng in** chọn tay được: tự động, từng
  khung bản vẽ, tờ giấy của file, cả bản vẽ trên 1 trang.
- **Xuất ra**: **mỗi file JWW → 1 PDF** (`<tên>.pdf`, mỗi khung một trang), **mỗi bản vẽ → 1 PDF**
  (`<tên>_01_<số bản vẽ>.pdf` – số / tên bản vẽ đọc từ khung tên, vd `軸組図_03_軸-3.pdf`), hoặc **gộp tất cả → 1 PDF**
  (mục lục: tên file, trong đó số bản vẽ từng trang). Mặc định lưu vào thư mục `PDF` cạnh file JWW đầu tiên; file PDF đã
  có thì hỏi ghi đè một lần. Chữ trong PDF tìm / chép được (font ＭＳ ゴシック nhúng phần dùng).
- Đang in: thanh tiến trình, nút **■ Dừng** (dừng sau file đang in, các file đã in vẫn giữ). Xong: nhật ký ghi từng file
  (số trang, kiểu vùng in, khổ, tỉ lệ) và file PDF ra (nhấp đúp để mở); file gộp được thêm vào danh sách và hiện ngay.
  File hỏng / JWW quá cũ (phiên bản 230, Jw_cad đời đầu – mở bằng Jw_cad rồi lưu lại) được bỏ qua và báo lại.
- Lựa chọn (vùng in, khổ, vừa khít, màu in, cách xuất, kiểu xem trước) được nhớ cho lần sau.

Đã thử trên 220 file JWW thật: 202 file in theo tờ giấy, 軸組図 ra 8 khung, 9 file tràn khổ giấy thu cả bản vẽ vào
một trang; 軸組図 (25.000 hình, 8 bản vẽ) in ra một PDF trong khoảng 1 giây. 249 bản vẽ gia công A4 (二次部材加工図):
gộp thành 1 PDF 10 giây (1,3 MB), mỗi file 1 PDF 15 giây (font nhúng một lần cho cả mẻ rồi tách ra từng file).

## Gộp nhiều file PDF thành một file

**PDF → Gộp file PDF thành 1…** (Ctrl+M). Hộp thoại liệt kê các PDF đang
chọn trong danh sách (chọn dưới 2 file: mọi PDF trong danh sách) theo thứ tự trong danh sách:

- **Đổi thứ tự**: kéo thả dòng, nút **▲ Lên / ▼ Xuống** (hoặc Ctrl+↑ / Ctrl+↓, chọn được nhiều dòng), **Sắp theo tên**.
  Thứ tự từ trên xuống là thứ tự trang trong file gộp.
- **＋ Thêm…**: thêm file PDF khác hoặc **ảnh** (JPG, PNG, BMP, TIFF nhiều trang, GIF) – mỗi ảnh một trang. Ảnh scan
  có độ phân giải (vd 300 dpi khổ A4) giữ đúng khổ giấy; ảnh chụp điện thoại (72 dpi, rộng 4000 px) được đặt vừa
  khổ A4 đứng / nằm theo chiều ảnh. **Bỏ ra** (phím Delete): bỏ file khỏi lần gộp này (không xoá file).
- **Chỉ lấy các trang đang tick**: hiện khi có file bị bỏ tick vài trang ở cột Trang – chỉ gộp các trang đang tick
  (cột Trang ghi `2/3`); bỏ dấu chọn để lấy cả file.
- **Mục lục (bookmark) mang tên từng file**: mở file gộp là thấy cột mục lục, bấm tên file để nhảy tới trang đầu của
  file đó; mục lục sẵn có của từng file được giữ, xếp bên dưới tên file.

Trang được **chép nguyên vẹn** (không vẽ lại thành ảnh): nét vector, chữ (vẫn chọn / tìm / chuyển sang JWW được), ảnh,
liên kết trong file, chú thích, ô nhập liệu (trùng tên giữa các file thì được đổi tên cho khỏi dính nhau), hướng xoay
trang, khổ giấy từng trang. Font và ảnh dùng chung giữa các đoạn trang của cùng một file chỉ ghi một lần. File gộp được
thêm vào danh sách và hiện ngay ở khung xem – chuyển sang JWW / DXF hay dịch như PDF thường.

- Không ghi đè lên file gốc; ghi ra file tạm rồi mới đổi tên nên lỗi giữa chừng không làm hỏng file cũ. File gộp đang
  có trong danh sách (đang mở xem) thì phải chọn tên khác.
- File có **mật khẩu mở**, file hỏng: bỏ qua, báo tên file và lí do (nhật ký + hộp thông báo). File chỉ cấm sửa / in
  (mật khẩu chủ) vẫn gộp được.

Đã thử: 13 bản vẽ + một file PDF 215 trang → 228 trang trong 2,4 giây, chữ / khổ / hướng xoay của từng trang giống
hệt bản gốc, 20,7 MB (các file gốc cộng lại 21,0 MB).

## Sửa file PDF (sắp xếp trang, đánh số, đóng dấu, nén, tách, mật khẩu)

Menu **PDF** (hoặc nút **✎ PDF** trên khung xem) làm việc với file PDF đang chọn trong danh sách. Trang được chép
nguyên vẹn – nét vector, chữ (vẫn chọn / tìm / chuyển sang JWW được), ảnh, liên kết, mục lục – không vẽ lại thành ảnh.
Mọi công cụ ghi ra file tạm rồi mới đổi tên, nên lỗi giữa chừng không làm hỏng file cũ. File kết quả được thêm vào danh
sách và hiện ngay ở khung xem; file đang có trong danh sách thì được đọc lại (số trang, ảnh thu nhỏ, bỏ kết quả chuyển
thử / bản dịch cũ của file đó).

### Sửa trang (Ctrl+E)

Cửa sổ ảnh thu nhỏ mọi trang (vẽ ở luồng nền, trang đang nhìn thấy vẽ trước – file vài trăm trang vẫn mở ngay):

- **Chọn**: bấm vào trang; Ctrl+bấm / Shift+bấm chọn nhiều; Ctrl+A chọn hết; ← → Home End đi giữa các trang.
- **Đổi thứ tự**: kéo thả (vạch xanh chỉ chỗ thả), hoặc Ctrl+← / Ctrl+→ dời các trang chọn một ô.
- **⟲ Xoay trái / ⟳ Xoay phải / ↻ 180°** (Ctrl+L / Ctrl+R): dưới ảnh ghi `↻90°` là độ xoay thêm.
- **Xoá** (Delete; luôn còn ít nhất 1 trang), **Nhân đôi** (Ctrl+D; trang nhân đôi là bản sao riêng),
  **＋ Trang trắng** (cùng khổ với trang đang chọn), **＋ Chèn file…** (PDF hoặc ảnh JPG / PNG / TIFF…, chèn sau trang
  đang chọn), **Trích ra file…** (các trang đang chọn thành file mới). Chuột phải: menu, có thêm **Đảo thứ tự các trang
  chọn**.
- **↶ Hoàn tác / ↷ Làm lại** (Ctrl+Z / Ctrl+Y) không giới hạn bước; **Cỡ ảnh** Nhỏ / Vừa / Lớn.
- **Lưu** (Ctrl+S) ghi đè file (hỏi một lần), **Lưu thành…** ghi ra file khác. Liên kết trong file và mục lục
  (bookmark) đi theo trang; trang bị xoá thì mục lục trỏ vào nó bị bỏ. Đóng cửa sổ khi chưa lưu thì hỏi lưu.

**PDF → Trích các trang đang tick ra file…**: các trang đang tick ở cột ảnh trang bên trái thành một file mới.

### Ghi chú, ký hiệu, tô màu, chữ ký (Ctrl+G)

PDF → **Ghi chú, ký hiệu, tô màu, chữ ký…** (Ctrl+G) mở trang đang xem trong cửa sổ ghi chú: lăn chuột phóng to quanh
con trỏ, kéo chỗ trống / chuột phải để di chuyển, ◀ ▶ (Page Up / Down) đổi trang. Công cụ (phím tắt trong ngoặc):

- **T Chữ** (T): bấm vào trang rồi gõ, nhiều dòng được (tiếng Việt, tiếng Nhật); tuỳ chọn nền trắng, khung.
- **✓ Ký hiệu** (K): ✓ ✗ ○ ◎ △ ▽ ☆ ● □; tam giác / tròn / vuông ghi được số hay chữ bên trong (tam giác sửa đổi △1,
  △2…). Bấm để đặt, bấm rồi kéo để đặt kèm cỡ.
- **▭ Khung** (R), **◯ Elip** (E), **☁ Mây sửa đổi** (C, 雲マーク), **╱ Đường thẳng** (L), **→ Mũi tên** (A, một hay hai
  đầu), **✎ Vẽ tay** (P). Giữ Shift: hình vuông / tròn, đường ngang / dọc / 45°.
- **Tô màu**: tick *Tô bên trong* cho khung / elip / mây / ký hiệu, hoặc **▰ Tô màu vùng** (G): bấm lần lượt các góc,
  nhấp đúp / Enter để khép vùng. **▌ Bút dạ quang** (H): kéo qua chữ. Màu tô trong suốt trộn kiểu *Multiply* như bút màu
  trên giấy: nét và chữ bên dưới vẫn đen rõ, không bị phủ mờ. Tô đặc 100 % (vd màu trắng) thì che hẳn chỗ đó.
- **✍ Chữ ký / ảnh** (I): chọn ảnh chữ ký hoặc con dấu 印鑑 (PNG, JPG… chụp / quét); nền giấy trắng tự thành trong suốt,
  chỉ còn nét mực. Bấm để đặt, kéo góc để đổi cỡ (giữ tỉ lệ). Ảnh vừa chọn dùng lại cho các lần bấm sau.
- **㊞ Đóng dấu** (S): dấu ngày 日付印 (chữ / ngày / tên), **dấu tên 認印** (vd クオン trong vòng tròn), khung chữ
  (承認, 検図済…) hoặc **dấu từ Excel**, bấm chỗ nào đóng chỗ đó; ô **Dấu đã lưu** lấy lại dấu đã lưu (cũng áp cho con
  dấu đang chọn), nút **Từ Excel…** tạo dấu từ file Excel (xem Công cụ PDF ▸ Đóng dấu).
- **↖ Chọn, dời** (V): bấm chọn ghi chú, kéo để dời (Shift: chỉ ngang / dọc), kéo ô vuông nhỏ ở góc để đổi cỡ (với
  đường thẳng: kéo đầu mút), nhấp đúp để sửa chữ, phím mũi tên nhích từng chút (Shift: 10 lần), Delete xoá. Đổi màu, nét
  (mm), cỡ (pt), độ đậm ở cột bên phải là đổi ngay ghi chú đang chọn (và thành mặc định cho lần vẽ sau của công cụ đó).
  Ctrl+C / Ctrl+V chép – dán; **Chép sang mọi trang** đặt ghi chú đang chọn lên mọi trang khác, cùng chỗ tương đối (trang
  khác khổ vẫn đúng góc).
- **↶ Hoàn tác / ↷ Làm lại** (Ctrl+Z / Ctrl+Y), Esc về công cụ Chọn.

Hình trong cửa sổ được vẽ bằng chính đoạn mã ghi file, nên thấy sao lưu vậy. **Lưu** (Ctrl+S, ghi đè – hỏi một lần) /
**Lưu thành…** (`<tên>_ghichu.pdf`): ghi chú thành nét / chữ thật của PDF (không phải chú thích annotation) – mở bằng
phần mềm nào, in ra đều thấy như nhau, đúng chiều cả trên trang xoay 90°; chữ Nhật nhúng font Yu Gothic / Meiryo.
**Sửa lại được sau khi lưu**: chương trình cất kèm trong PDF bản ghi các ghi chú / con dấu đã vẽ (lớp riêng, gắn vào
đúng lớp nét đó); mở lại cửa sổ Ghi chú là mọi chữ, ký hiệu, con dấu đã lưu hiện lại để chọn, dời, đổi chữ / màu / cỡ,
xoá, rồi lưu đè – lớp cũ được thay hẳn, file không phình ra sau nhiều lần lưu. Con dấu đóng ở Công cụ PDF ▸ Đóng dấu
(và `--stamp-pdf`) cũng sửa / dời / xoá được như vậy. Thanh trên ghi *(đã lưu, vẫn sửa được)* khi không có gì mới. File
lưu bằng bản cũ hơn, hoặc đã bị phần mềm khác ghi lại làm mất lớp này, thì ghi chú cũ nằm chết trên trang như nét
thường. Đóng cửa sổ khi chưa lưu thì hỏi lưu. Thử: 15 ghi chú đủ loại trên file 3 trang (2 trang A3 xoay 90° + 1 trang A4),
lưu 0,3 giây.

### Công cụ PDF

Một hộp thoại 7 tab; bấm **Thực hiện…** rồi chọn tên file ra (mặc định cạnh file gốc: `<tên>_sotrang.pdf`,
`_dau.pdf`, `_nen.pdf`, thư mục `<tên>_tach`, `_matkhau.pdf`, `_bomatkhau.pdf`, thư mục `<tên>_anh`, `_bang.xlsx`;
chọn đúng file gốc là ghi đè).

- **Đánh số trang**: mẫu `{n} / {N}`, `- {n} -`, `P.{n}`, `{n}頁`, `No.{n}`… (`{n}` = số trang, `{N}` = số cuối) hoặc tự
  gõ; vị trí (dưới / trên × trái / giữa / phải, giữa trang), cỡ chữ, số bắt đầu, **đánh từ trang** (vd 2: bìa không
  đánh số), màu, cách mép; chỉ các trang đang tick. Số luôn đứng thẳng theo chiều trang đang hiện, kể cả trang xoay
  90° / 270°.
- **Đóng dấu**: **dấu ngày tròn 日付印** (chữ trên – ngày – tên dưới như con dấu Nhật), **khung chữ** (承認, 確認, 検印,
  参考図, 施工図… và dòng 2 là ngày), **dấu tên tròn 認印** (gõ tên, vd `クオン`: chữ Nhật viết dọc từ trên xuống trong
  vòng tròn, mỗi chữ cao bằng nhau và kéo ngang cho vừa như con dấu khắc, font UD デジタル教科書体; tên từ 5 chữ hoặc có
  dấu cách như `グエン クオン` chia hai cột, cột phải đọc trước; tên Latin / kiểu "chữ ngang" viết một dòng, `Nguyen
  Cuong` hai dòng; cỡ = đường kính mm, 認印 thường 10,5–12), **dấu từ Excel** (xem dưới), **chữ chìm chéo trang** (độ
  đậm thấp, cỡ 0 = tự vừa trang);
  **Dấu đã lưu**: chỉnh dấu xong bấm **Lưu dấu** (gõ tên vào ô, để trống = lấy chữ trên dấu làm tên), lần sau chọn lại
  trong ô là có đủ kiểu, chữ, cỡ, màu (dấu ngày lưu khi để ngày hôm nay thì luôn lấy ngày hôm nay); **Xoá** bỏ dấu đã
  lưu. Dấu đã lưu dùng chung cho cửa sổ Ghi chú và dòng lệnh, nằm ở `%APPDATA%\PDF2JWW\stamps.json`; vị trí, cỡ, màu đỏ /
  xanh / đen / xám, độ đậm; mọi trang / trang đầu / trang đang xem / các trang đang tick. Chữ Nhật dùng font Yu Gothic /
  Meiryo, tiếng Việt dùng Arial. Bên phải tab là **hình xem trước** trang đích với con dấu đúng cỡ, màu, chỗ (đổi thông
  số là thấy ngay); **kéo con dấu trên hình** để đặt chỗ bất kỳ – Vị trí chuyển thành *Tự đặt (kéo trên hình)*, các trang
  khác khổ đóng cùng chỗ tương đối; chọn lại một góc ở Vị trí để về góc.
  **Tạo con dấu bằng Excel** (nút **Từ Excel…** cạnh Dấu đã lưu, hoặc chọn kiểu *Dấu từ Excel*): vẽ con dấu trong Excel
  như vẽ bảng – ô kẻ khung 検印欄 承認 / 照査 / 設計, chữ màu, hình tròn có chữ dọc, logo… – **mỗi trang tính một dấu**,
  lưu file rồi chọn file đó. Chương trình mở bản sao của file bằng Excel chạy ẩn (chỉ đọc, tắt macro, không đụng cửa sổ
  Excel đang mở), xuất từng trang tính ra PDF và cắt sát phần có nét: con dấu là **nét vector + chữ thật** đúng như in từ
  Excel (in A3 vẫn sắc, tìm chữ được), giữ nguyên màu trong Excel. Mỗi trang tính thành một dấu trong ô Dấu đã lưu (tên =
  tên trang tính; trang tính tên mặc định Sheet1 → tên file), cỡ = **bề rộng mm** (mặc định đúng cỡ in từ Excel), cao
  theo tỉ lệ; dùng được cả trong cửa sổ Ghi chú và dòng lệnh (`--stamp-pdf 検印欄`). Cần Microsoft Excel trên máy (chỉ
  lúc tạo dấu; dấu đã tạo thì dùng ở máy không có Excel cũng được). Thử: file 3 trang tính (検印欄, 済, trang trống) →
  2 dấu trong 2 giây.
- **Giảm dung lượng**: Nhẹ (ảnh trên 250 dpi còn 200 dpi), **Vừa** (150 dpi, khuyên dùng – in A3 vẫn rõ), Mạnh (100
  dpi). Chỉ ảnh trong PDF (bản scan, ảnh chụp) được giảm độ phân giải và nén lại; nét vector, chữ, khổ giấy giữ nguyên;
  đối tượng trùng / thừa được dọn. Trang nào ghi lại bị khác bản gốc (vd ảnh nhúng có không gian màu lạ) tự giữ đúng
  trang gốc; file không nhỏ đi được thì giữ nguyên. Đã thử: file PDF 215 trang 19,3 → 18,3 MB (~21 giây, mọi trang
  giống hệt bản gốc), bản scan 7,5 → 3,4 MB, bản vẽ toàn nét vector giữ nguyên.
- **Tách file**: mỗi trang một file (thêm tên bản vẽ đọc từ khung tên vào tên file, vd `<tên>_p03_基礎伏図.pdf`), mỗi N
  trang, theo khoảng trang `1-3, 4-10, 11-`, theo mục lục cấp 1 (mỗi chương một file, tên file là tên mục). Mỗi file
  giữ trang, liên kết và phần mục lục của nó.
- **Mật khẩu**: đặt **mật khẩu mở file** (mã hoá AES-256) và / hoặc **giới hạn quyền** in / chép chữ / sửa (cần mật
  khẩu chủ để đổi); **gỡ mật khẩu / giới hạn quyền**. Mật khẩu không được lưu ở đâu cả.
- **Xuất ảnh** (PDF → *Xuất trang ra ảnh*): mỗi trang một file **PNG** (nét rõ, không mất chất lượng), **JPG** (nhẹ, hợp
  bản scan / ảnh chụp) hoặc **TIFF** (nén LZW, cho máy in / lưu trữ), 96–600 dpi (200: xem, gửi mail; 300–400: in),
  ảnh màu hoặc ảnh xám; mọi trang / trang đang xem / các trang đang tick / khoảng trang `1-3, 7`. Tên file có số trang và
  tên bản vẽ (`<tên>_p03_基礎伏図.png`), ghi vào thư mục `<tên>_anh`. Ảnh có ghi dpi nên in ra đúng khổ giấy. Trang quá
  lớn (trên 89 triệu điểm ảnh, vd A0 ở 600 dpi) được hạ dpi cho vừa bộ nhớ (nhật ký ghi dpi thật). Thử: A3 200 dpi
  3309 × 2339 px, 0,2 giây.
- **Bảng → Excel** (PDF → *Bảng → Excel*): các **bảng kẻ ô** (鉄骨部材リスト, 基礎リスト, bảng trong thuyết minh /
  施工計画書…) được nhận theo đường kẻ và ghi ra một file `.xlsx`: mỗi trang có bảng là một sheet (`p16 構造16
  鉄骨部材リスト`), **ô gộp giữ nguyên** (ô 柱 chiếm 4 dòng vẫn là một ô), chữ xuống dòng trong ô giữ nguyên, **số ghi thành
  số** (`1,280` → 1280; `040`, `12-D22` vẫn là chữ), chữ giãn cách trong ô tiêu đề được ghép lại (`部 位` → `部位`), mỗi ô
  có viền. Trang có nhiều bảng: các bảng xếp dưới nhau, mỗi bảng một dòng tiêu đề `Bảng 2 (3 × 2)`. Khung bản vẽ + khung
  tên bao quanh bảng thật bị bỏ. Mặc định mở file Excel khi xong. Không cần cài Excel hay thư viện Excel (file được ghi
  trực tiếp theo chuẩn .xlsx). Thử: 構造16 鉄骨部材リスト → bảng 52 dòng × 5 cột (部位 / 符号 / 部材 / 材質 / 備考, 14 ô
  gộp), 0,8 giây; file PDF 215 trang → 170 bảng trong 126 sheet, 44 giây.
  Giới hạn: bảng không có đường kẻ ô (chỉ căn cột bằng dấu cách) và trang chữ đã thành nét / ảnh scan không nhận được;
  bản vẽ thường (mặt bằng, mặt đứng nhiều đường thẳng) có thể bị nhận nhầm thành bảng – chọn đúng các trang có bảng.

**File có mật khẩu mở**: khi thêm vào danh sách, chương trình hỏi mật khẩu rồi lưu bản không mật khẩu
`<tên>_bomatkhau.pdf` cạnh file gốc – xem, chuyển sang JWW / DXF, dịch, sửa đều dùng bản đó (thêm lại file gốc thì dùng
lại bản đã có nếu nó mới hơn file gốc). Bấm Cancel: bỏ qua file. File vừa đặt mật khẩu không thêm vào danh sách (bấm
**Mở file** để mở bằng chương trình đọc PDF). File chỉ giới hạn quyền (không có mật khẩu mở) vẫn xem / chuyển / sửa bình
thường, nhưng file sửa ra không còn giới hạn đó (nhật ký nhắc; cần thì đặt lại ở tab Mật khẩu).

## Tìm chữ trong bản vẽ (Ctrl+F)

**Công cụ → Tìm chữ trong bản vẽ…** (Ctrl+F, nút **🔍 Tìm** trên khung xem): tìm trong **file đang xem** hoặc **mọi file
trong danh sách** (PDF, JWW, DXF) – vd tìm `H-300x150` trong cả bộ bản vẽ, `M20` để đếm số chỗ ghi bu lông M20, `X3` để
mở các bản vẽ có trục X3.

- **So khớp hợp với bản vẽ Nhật**: không phân biệt chữ toàn cỡ / nửa cỡ (`Ｈ－３００` = `H-300`, `ｱﾝｶｰﾎﾞﾙﾄ` =
  `アンカーボルト`), hoa / thường, dấu cách (`部 位` = `部位`, `H - 300` = `H-300`); `x` giữa hai chữ số = `×` (`350x350`
  tìm ra `350×350` và `350 x 350`; `X1` không lẫn với `×100`); `Φ` = `φ` = `ø`; các kiểu gạch ngang `−–—‐` = `-`. Chữ CAD
  bị cắt thành nhiều mẩu trên cùng một dòng được nối lại trước khi tìm.
- **Danh sách kết quả**: file, trang, **tên bản vẽ** (đọc từ khung tên), dòng chữ có chỗ tìm thấy; dòng cuối ghi tổng số
  chỗ / trang / file. Kết quả hiện dần trong lúc tìm; chỗ đầu tiên được mở ngay.
- **Bấm một dòng** (hoặc **Sau ▶ / ◀ Trước**, F3 / Shift+F3): mở file / trang đó, **phóng tới chỗ tìm thấy** (chữ đủ lớn
  để đọc) và **tô sáng mọi chỗ trên trang** – khung cam, chỗ đang chọn khung đỏ. Khung tô sáng đi theo khi phóng / kéo;
  đóng hộp thoại thì bỏ tô sáng. Đang ở chế độ Kết quả / Chồng hình / So sánh thì chuyển về trang PDF gốc.
- **File JWW / DXF**: tìm trong chữ, chữ của kích thước (寸法図形), chữ trong khối (JWW) và TEXT / MTEXT / thuộc tính
  khối / chữ của DIMENSION (DXF); bấm dòng là mở bản vẽ ở khung xem và tô sáng như PDF (vd bóng trục `X1`).
- **Lưu kết quả (CSV)…**: mọi chỗ tìm thấy (kể cả khi danh sách chỉ hiện 3.000 dòng đầu) ra file CSV mở bằng Excel.
- Trang **chữ đã thành nét / ảnh scan** không có lớp chữ nên không tìm được (hộp thoại ghi số trang loại này); OCR
  không chạy khi tìm vì mất 4–10 giây mỗi trang.

Thử với 3 bản vẽ PDF + 1 file JWW: `H-300x150` → 7 chỗ trong 構造16 (`H - 300 x 150 x 6.5 x 9`) và 構造28
(`H-300×150×6.5×9`); `ＨＴＢ` (gõ toàn cỡ) → `HTB 2-M16 F8T`, `HTB 3-M20(F8T)`; mỗi trang A3 tìm trong ~10 ms.

## Cập nhật phiên bản mới

Mã nguồn và các bản phát hành nằm trên GitHub: <https://github.com/cuongnamviet17-gif/pdf-to-jww>.

- **Trợ giúp → Kiểm tra cập nhật…**: hỏi GitHub bản phát hành mới nhất; có bản mới thì hiện ghi chú thay đổi và nút
  **Cập nhật ngay**. Chương trình tải bản mới, tự đóng, chép đè lên thư mục cài đặt rồi mở lại; file khác của bạn
  trong thư mục đó (bản vẽ, thiết lập) không bị đụng tới. Thiết lập, dấu đã lưu nằm ở `%APPDATA%\PDF2JWW` nên giữ nguyên.
- **Trợ giúp → Tự động cập nhật** (bật sẵn): mỗi lần mở chương trình (nhiều nhất một lần / 20 giờ) tự kiểm tra; có bản
  mới thì nút **⬆ Có bản mới v…** hiện ở góc phải trên, bản EXE tự tải nền và **tự cài khi bạn đóng chương trình**
  (bấm nút ⬆ để cài ngay). Tắt mục này thì không kiểm tra, không tải gì.
- Chạy từ mã nguồn (`PDF to DXF.bat`) trong thư mục `git clone`: cập nhật bằng `git pull` (chỉ tua tới, không đè thay
  đổi riêng của bạn). Thư mục mã nguồn không phải bản git thì tải mã nguồn của bản phát hành và chép đè như bản EXE.
- Kiểm tra cập nhật chỉ gửi một yêu cầu đọc tới `api.github.com` / `github.com`, không gửi thông tin gì của bạn. Máy không có mạng:
  bỏ qua, không báo lỗi (trừ khi bấm Kiểm tra cập nhật).
- Người phát hành: `python build_exe.py` tạo `dist/PDF-to-JWW-v<phiên bản>-win64.zip`; tạo bản phát hành trên GitHub
  với tag `v<phiên bản>` (đúng `APP_VERSION` trong `app.py`) và đính kèm file ZIP đó, vd
  `gh release create v2.1 "dist/PDF-to-JWW-v2.1-win64.zip" --notes "…"`.

## Báo lỗi → sửa → cập nhật

Máy nào gặp lỗi thì gửi báo lỗi bằng một nút. Người phát triển nhận được báo lỗi, sửa rồi phát hành bản mới, và máy đó
tự cập nhật lên bản đã sửa.

- **Trợ giúp → Gửi báo lỗi…**, hoặc nút **⚠ Báo lỗi** ở góc phải trên. Nút này hiện ra khi chương trình gặp lỗi ngoài
  dự kiến. Lần đầu gặp lỗi như vậy trong một lần mở, chương trình hỏi luôn có gửi báo lỗi không.
  - Hộp thoại có ô **Mô tả lỗi** (bạn đã làm gì, chương trình báo gì) và ô **Tên** (không bắt buộc, được nhớ cho lần sau).
  - Chọn gửi kèm những gì: **nhật ký lỗi** và **ảnh chụp cửa sổ chương trình** (tick sẵn), **file đang xem** (tick khi muốn
    gửi bản vẽ để tìm lỗi nhanh hơn, tối đa 15 MB).
  - **Xem nội dung sẽ gửi** cho xem trước toàn bộ. Tên đăng nhập và tên máy trong đường dẫn file được ẩn đi.
- Mỗi báo lỗi có một mã, vd `ERR-7KQ2M`. Không gửi được (mất mạng, chưa cài nơi nhận) thì chương trình hỏi lưu báo cáo
  thành file ZIP trên Desktop để gửi tay. **Lưu ra file…** cũng lưu ZIP được bất cứ lúc nào.
- **Nhật ký lỗi** nằm ở `%LOCALAPPDATA%\PDF2JWW\logs\errors.log` (**Trợ giúp → Mở thư mục nhật ký lỗi**). Mỗi lỗi
  khi chuyển đổi, in, lưu… được ghi kèm chi tiết kỹ thuật (traceback), giữ khoảng 1 MB gần nhất.
- Chương trình không mở được: hiện hộp thoại hỏi gửi báo lỗi, không gửi được thì lưu ZIP ra Desktop.
- **Khi bản sửa được phát hành**: nếu ghi chú bản phát hành có mã báo lỗi của máy, máy đó hiện "Bản v… đã sửa lỗi bạn
  báo (ERR-…)" và mở hộp thoại cập nhật (một lần). Bật Tự động cập nhật thì bản mới đã được tải sẵn, cài khi đóng
  chương trình.

**Người phát triển: nơi nhận báo lỗi (Google, cài một lần)**

- Báo lỗi gửi tới một web app Google Apps Script chạy bằng tài khoản Google của bạn: `tools/bug_report_receiver.gs`.
  - File ZIP được lưu vào thư mục Google Drive **PDF2JWW – Báo lỗi**.
  - Mỗi báo lỗi thành một dòng trong bảng tính cùng tên, có cột *Trạng thái* để tự đánh dấu.
  - Bạn nhận một email cho mỗi báo lỗi.
- Máy gửi không cần tài khoản, chương trình không chứa mật khẩu hay token. Có giới hạn 30 báo lỗi / giờ, 80 / ngày.
- Cách cài:
  1. Làm theo hướng dẫn ở đầu file `.gs`: dán vào script.google.com, chạy hàm `setup`, rồi Triển khai → Ứng dụng web
     (*Thực thi với tư cách: Tôi*, *Người có quyền truy cập: Bất kỳ ai*).
  2. Ghi URL `https://script.google.com/macros/s/…/exec` vào file `report_url.txt` ở gốc repo rồi đẩy lên GitHub.
     Chương trình đọc file này khi gửi báo lỗi, nên đổi nơi nhận không cần phát hành bản mới. Chỉ địa chỉ
     `https://script.google.com/…` được dùng.
- Sửa lỗi xong: phát hành bản mới, ghi mã báo lỗi vào ghi chú bản phát hành (vd `- Sửa lỗi in JWW bị treo (ERR-7KQ2M)`).

## Dịch PDF bằng Google Dịch

Dịch chữ tiếng Nhật trên bản vẽ PDF sang **tiếng Việt, tiếng Anh, tiếng Indonesia, tiếng Myanmar, tiếng Philippines,
tiếng Thái, tiếng Khmer, tiếng Lào, tiếng Nepal, tiếng Hindi, tiếng Bengal, tiếng Sinhala, tiếng Mông Cổ, tiếng Uzbek,
tiếng Trung (giản thể / phồn thể), tiếng Hàn, tiếng Bồ Đào Nha, tiếng Tây Ban Nha**. Chỉ dịch PDF: file JWW / DXF xuất ra
không có bản dịch. Các lệnh nằm ở **PDF → Dịch (Google Dịch)**, và ở nút **▾** cạnh nút **文A Dịch** trên khung xem:

- **Dịch sang**: chọn ngôn ngữ (tên kèm chữ của chính ngôn ngữ đó: Tiếng Myanmar – မြန်မာ).
- **Lưu PDF đã dịch…**: ghi một file PDF mới gồm các trang đã chọn của file đang xem (hoặc bản vẽ JWW / DXF đang xem),
  mỗi dòng chữ Nhật được che bằng một ô vàng nhạt có bản dịch vừa trong ô; phần còn lại của bản vẽ giữ nguyên. Chữ
  chọn và chép ra được. Không ghi đè file gốc.
- **Dịch mọi PDF**: dịch mọi file PDF trong danh sách (các trang đã chọn), ghi `<tên>_<ngôn ngữ>.pdf` (vd
  `bản vẽ_my.pdf`) vào **Thư mục xuất** – để trống thì cạnh file gốc. Nút ▶ đổi thành **Dừng** khi đang dịch.
- **文A Dịch** (nút ở hàng chế độ xem): phủ bản dịch lên bản vẽ đang xem, như Google Ống kính. Dùng được ở mọi chế độ xem
  (PDF, Kết quả, Chồng hình, So sánh) và cho cả file JWW / DXF. Rê chuột lên ô vàng để thấy chữ gốc ở dòng thông tin.
  Thu nhỏ quá thì ô không hiện chữ (chữ quá nhỏ), phóng to để đọc. Trang chữ nét được OCR trước.
  **Phần mềm không tự dịch**: mỗi lần bấm chỉ dịch trang đang xem. Sang trang khác, mở file khác hay đổi ngôn ngữ thì
  nút tự tắt, bản dịch ẩn đi; muốn dịch trang đó thì bấm 文A Dịch lần nữa (trang đã dịch thì hiện lại ngay, không gửi
  lại). Mở app lên nút luôn ở trạng thái tắt (không nhớ từ lần trước).
- **Từ điển riêng…**: mở file từ điển của ngôn ngữ đang chọn – `%APPDATA%\PDF2JWW\tu_dien_vi.txt`, `tu_dien_my.txt`,
  `tu_dien_id.txt`… – mỗi dòng `chữ Nhật = bản dịch`. Từ trong file này được ưu tiên hơn từ điển có sẵn và Google; lưu
  file rồi bật lại 文A Dịch hoặc lưu lại PDF. Nên cho người đọc bản vẽ (người Myanmar, Indonesia…) sửa / thêm các thuật
  ngữ hay gặp vào đây.

**Sách, tài liệu, bản scan: dịch theo đoạn văn.** Bản vẽ có chữ ngắn, rời rạc nên được dịch từng dòng (ô vàng).
Trang tài liệu – sách, giáo trình, tiêu chuẩn, thuyết minh, catalog, bảng Excel, mục lục – được nhận ra tự động (trang
scan: một ảnh phủ cả trang, kể cả trang xoay; trang có từ 8 dòng chữ Nhật dài; trang mà câu văn – dòng ≥ 10 chữ có 、
。 – chiếm từ 20 % số dòng chữ Nhật, như catalog chia cột hẹp; hoặc trang nhiều chữ – ≥ 15 dòng, ≥ 150 chữ Nhật – mà
ít nét vẽ – ≤ 300 nét hoặc ≤ 2 nét mỗi dòng chữ: bảng kiểm tra xuất từ Excel, mục lục, thuyết minh kèm bảng nhỏ; 380
trang bản vẽ CAD thử không trang nào lọt vào) và dịch khác. Bản vẽ có ô ghi chú vẫn dịch từng dòng. Trang ảnh mà có nhiều
chữ thật (≥ 300 chữ Nhật) dùng chữ thật thay vì OCR:

1. **Trang scan**: chữ được đọc lại bằng OCR tiếng Nhật có sẵn của Windows (~0,5 giây/trang, 288 dpi). Lớp chữ ẩn có
   sẵn trong file không dùng: máy scan hay OCR sai ngôn ngữ – sách 鉄骨製作管理技術者教本 scan bằng máy LANIER + Acrobat
   có lớp chữ ẩn toàn ký tự rác ("l\iJ(1f~ff~m!tt1…"). Lỗi quen của OCR được sửa: "。" cuối câu đọc thành 0, 力 thành カ.
2. **Gộp dòng thành đoạn**: dòng ngay bên dưới, cùng cột, cùng cỡ chữ; dòng trước phải chạy tới lề phải (dòng ngắn =
   hết đoạn); dòng thụt đầu = đoạn mới. Một câu tiếng Nhật trải qua nhiều dòng – dịch từng dòng sẽ ra câu cụt. Dòng bắt
   đầu bằng số mục / dấu đầu dòng (・ ① (1) 1−1） 第3章…) hoặc có số mục đứng riêng bên trái (mục lục) luôn là mục mới;
   mục thụt treo ("(1)　本工事の…" rồi các dòng sau thẳng hàng với chữ) được gộp cả mục. Không gộp qua đường kẻ
   ngang (hai ô bảng); chữ của hai ô cạnh nhau nằm chung một dòng PDF được tách riêng; chữ giãn cách từng chữ
   ("測　定　方　法", "レ　ベ　ル") được ghép lại thành một từ để dịch.
3. **Dịch cả đoạn** theo ngữ cảnh câu. Không giữ chỗ thuật ngữ như với bản vẽ (làm vỡ câu: 断面積 thành "tích mặt cắt",
   構造 tách thành 構 + 造); cả đoạn trùng một mục từ điển (tiêu đề, nhãn hình) thì dùng từ điển. Số thập phân giữ dấu
   chấm như bản gốc (0.2%, không thành 0,2%).
4. **Ghi vào khung đoạn**: ô cùng màu nền giấy che chữ Nhật, bản dịch tự ngắt dòng, cỡ chữ thu cho vừa khung (các đoạn
   văn trên trang gần cùng cỡ). Giữ chữ ≥ 85 % cỡ gốc trước: kéo dài sang phải tới chữ / đường kẻ bên cạnh, rồi xuống
   dòng vào chỗ trống bên dưới (dừng trước đoạn kế tiếp – hai đoạn không chồng lên nhau); vẫn không vừa mới thu nhỏ
   thêm. **Bảng**: đường kẻ ô là biên – bản dịch nằm trong ô của nó, ô che không phủ lên đường kẻ (lưới bảng giữ
   nguyên). Hình, ảnh, công thức giữ nguyên – nhãn chữ trong hình cũng được dịch.

Nút 文A Dịch cũng hiện bản dịch theo đoạn cho trang tài liệu. Một trang bị lỗi thì giữ nguyên bản gốc, nhật ký ghi
số trang, các trang khác vẫn dịch.

**Chữ cần ghép dấu.** Chữ Myanmar, Khmer, Thái, Lào, Hindi, Nepal, Bengal, Sinhala phải được "ghép" (dấu nguyên âm đứng
trước phụ âm, chữ chồng, dấu trên / dưới) mới đọc được; ghi từng ký tự rời (như PyMuPDF `insert_text`) thì vỡ chữ. Bản
dịch được dàn bằng bộ dàn chữ HTML của MuPDF (có ghép dấu), font Windows có sẵn: Myanmar Text, Leelawadee UI (Thái,
Khmer, Lào), Nirmala UI (Hindi, Nepal, Bengal, Sinhala), Microsoft YaHei / JhengHei (tiếng Trung), Malgun Gothic (tiếng
Hàn), Segoe UI (chữ Latinh, chữ Kirin). Mỗi font chỉ nhúng một lần mỗi trang (các phần chữ dùng tới).

**Tiếng Việt, tiếng Anh: từ điển có sẵn.** Google dịch sai nhiều thuật ngữ kết cấu (通り芯 → "lõi đường phố", 母屋 →
"nhà chính", ブレース → "niềng răng", 胴縁 → "thân", ガセット → "vách ngăn") và đổi số (6.5 → 6,5). Vì vậy:

1. Có sẵn **từ điển ~330 thuật ngữ** bản vẽ kết cấu thép / BTCT (khung tên, loại bản vẽ, trục – cao độ, cấu kiện, bản
   thép, bu lông – hàn, sơn – mạ, kiến trúc) bằng tiếng Việt và tiếng Anh, cùng quy tắc `2階` → tầng 2 / 2F,
   `地下1階` → tầng hầm 1 / B1F.
2. Dòng chữ chỉ gồm thuật ngữ, số, quy cách được ghép ngay trên máy, **không cần Internet**. Danh từ ghép tiếng Nhật
   đặt từ bổ nghĩa trước, tiếng Việt đặt sau, nên thứ tự được đảo: 梁天端 → **Đỉnh dầm**, 2階床伏図 → **Mặt bằng kết cấu
   sàn tầng 2**, Y1通り軸組図 → **Bản vẽ khung trục Y1**, X1通り → **Trục X1**, ガセットPL-9 → **Bản mã PL-9**,
   母屋 C-100×50×20×2.3 @910 → **Xà gồ C-100×50×20×2.3 @910**.
3. Dòng còn chữ Nhật khác: thuật ngữ và mọi số / quy cách được thay bằng `{0}`, `{1}`… rồi mới gửi Google Dịch (Google
   giữ nguyên các dấu này), sau đó điền lại: 柱と梁の取合い → **Chỗ tiếp giáp của cột và dầm**, ※ボルト孔は現場合わせ →
   **\* Lỗ bu lông là căn chỉnh tại công trường**. Dòng không có chữ Nhật (H-300×150×6.5×9, S=1/100…) giữ nguyên.

**Các ngôn ngữ khác: dịch qua tiếng Anh.** Chưa có từ điển có sẵn cho các ngôn ngữ này, và Google dịch rời từng thuật ngữ
rất hay sai: "beam" (dầm) sang tiếng Myanmar, Thái, Nepal, Philippines là "tia sáng", "gusset" (bản mã) sang tiếng Myanmar
là "gió mạnh", sang tiếng Thái là "đũng quần", "girt" (xà gồ tường) sang tiếng Indonesia là "quần áo", 縮尺 sang tiếng
Trung là 规模 (quy mô). Vì vậy:

1. Chữ Nhật → câu tiếng Anh, thuật ngữ theo từ điển tiếng Anh ở trên (đúng nghĩa kết cấu), số / quy cách giữ chỗ. Từ
   dễ hiểu nhầm được viết rõ hơn: 梁 → "structural beam", 柱 → "structural column", 縮尺 → "drawing scale", 伏図 / 立面図 /
   断面図… → "… drawing".
2. Mỗi cụm thuật ngữ được dịch sang ngôn ngữ đích rồi **dịch ngược lại sang tiếng Anh để kiểm tra**: không ra đúng cụm
   tiếng Anh ban đầu (hoặc rơi vào nghĩa sai đã biết như "tia sáng") thì **giữ nguyên tiếng Anh** – người đọc bản vẽ vẫn
   hiểu "Gusset PL-9", "Grid line" hơn là một từ sai nghĩa.
3. Câu tiếng Anh → ngôn ngữ đích: thuật ngữ đã kiểm tra đúng để Google dịch theo ngữ cảnh câu; số, quy cách và thuật ngữ
   giữ tiếng Anh được điền lại sau.

Ví dụ (bản vẽ mẫu): 屋根伏図 → tiếng Indonesia **Gambar denah atap**, tiếng Trung **屋顶平面图**; 梁天端 → **Bagian atas balok
struktural**, **结构梁顶部**, tiếng Thái **ด้านบนของคานโครงสร้าง**; 縮尺 → **Skala gambar**, **绘图比例**, tiếng Myanmar
**ပုံဆွဲစကေး**; 4-M20アンカーボルト → **4-M20 baut jangkar**, **4-M20 地脚螺栓**. Chất lượng vẫn là của Google Dịch: tiếng
Myanmar, Bengal, Sinhala có nhiều thuật ngữ phải để tiếng Anh; hãy thêm các từ hay gặp vào **Từ điển riêng**.

Kết quả của Google được nhớ trong `%APPDATA%\PDF2JWW\dich_cache.json`: lần sau không gửi lại. Google dịch được 150 dòng
mỗi lần gọi; một trang bản vẽ cần 1–4 lần gọi (~1–4 giây lần đầu).

**Riêng tư và mạng.** Chữ trên bản vẽ (tên công trình, ghi chú…) được gửi tới Google Dịch
(`translate.googleapis.com`), chỉ khi bấm 文A Dịch, Lưu PDF đã dịch hoặc Dịch mọi PDF. Mất mạng hoặc Google từ chối: dòng
nào dịch được bằng từ điển (tiếng Việt, tiếng Anh) vẫn được dịch, các dòng còn lại để nguyên, nhật ký ghi rõ lỗi.

## PDF chữ đã thành nét (OCR)

Một số PDF không còn chữ: mọi chữ đã bị in thành nét vẽ (vd `T7325_図面変更点.pdf` in qua CubePDF – 0 ký tự chữ, 10.000–41.000
nét mỗi trang). Khi ô **Nhận chữ từ nét (OCR)** (tab Nhận dạng, mặc định bật) bật, trang loại này được tự nhận ra và đọc
lại bằng **OCR có sẵn của Windows 10/11** (tiếng Nhật, không cần cài phần mềm OCR riêng; khoảng 4–10 giây/trang):

- **Nhiều lượt đọc, chọn bằng bỏ phiếu.** Mỗi trang được đọc ở 360 dpi bản **làm dày nét** 1 điểm ảnh (đọc số tốt – nét
  0,08 mm quá mảnh, số 6 bị đọc thành 5) và bản **không làm dày** (đọc chữ Nhật nhiều nét tốt hơn hẳn: 電, 鋼, 鉄…), cả
  ngang lẫn xoay 90° (chữ dọc); thêm một lượt 576 dpi và đọc lại **khung tên** ở 720 dpi. Mỗi chỗ chữ lấy dòng **phủ được
  nhiều nét chữ nhất** và được nhiều lượt đọc giống nhau nhất; chữ số lấy theo đa số các lượt (`X6` chứ không `X5`).
- **Đọc lại phần còn sót.** Sau đó trang được vẽ lại chỉ còn những nét chữ chưa đọc được (bỏ vòng bóng trục, đường dẫn
  chú thích, gạch chân, chữ đã đọc) rồi đọc lần nữa: `▽GL`, `▽R階`, `△BL`. Cuối cùng các nét còn sót được gom thành
  từng dòng chữ (theo cỡ chữ và khoảng cách), ghép vào một ảnh nhỏ **kéo giãn ngang** – font CAD hẹp nên OCR không đọc
  được ở tỉ lệ thật: chữ trong **bóng trục** `X1`…`X6`, `Y1`, `Y2`, số trong vòng tròn nhỏ, tiêu đề chữ to giãn cách
  `姿 図`, `塔時計`, số kích thước đứng nằm sát đường kích thước.
- **Lọc rác:** ký hiệu bu lông, mũi tên, gạch chéo hay bị đọc thành chữ lẻ (`事 物`, `下丁`, `〇〇`, `に・・当`) – các
  dòng này bị bỏ; chữ Hán hiếm (ngoài JIS cấp 1) hay ký tự lạ coi như đọc sai; dòng 1 ký tự ở các lượt sau phải được
  2 lượt khác đọc giống hệt.
- Ghép chữ giãn cách (`1 2 8 0` → `1280`) nhưng **tách số dính** (`37.537.5` → `37.5` `37.5`, `380 20` → hai kích thước
  riêng); sửa lỗi quen của chữ CAD nét đơn: `2?60`→`2760`, `1152D`→`11520`, `6D`→`60`, `う0`→`50`, `[122D]`→`[1220]`,
  `中15`→`φ15`, `)(6`→`X6` (bóng trục), `平面国`→`平面図`, `ュこット`→`ユニット`, `鉄骨ー式`→`鉄骨一式`, `めつき`→`めっき`
  (giữ `D10`, `D13` – ký hiệu thép gân).
- Chữ đọc được đi vào các bước sẵn có như chữ thật, nên với T7325 mọi thứ **tự động**:
  - tỉ lệ đọc từ khung tên (`尺度` / ô `1/40` riêng – ưu tiên hơn `S=1/5` của hình chi tiết): 1/40, 1/30 ×5, 1/5;
  - **hệ số in tự tìm** từ số kích thước: ×1,4419–1,4463 trên 20–58 kích thước mỗi trang (bản A2 in vừa A3; tay đo
    được 1,4436) – trước đây chỉ tự hiệu chỉnh khi lệch ≤ 10 %, giờ nhận cả bản in thu nhỏ nhiều khi ≥ 6 kích thước
    (≥ 30 %) cùng khớp một hệ số;
  - nhận kích thước (寸法), bóng trục; số và tên bản vẽ (`名称` → dòng dưới tên công trình; `図番`) cho tên file,
    ảnh thu nhỏ và so sánh bản cũ: `T7325_図面変更点_p6_2T7325(6 7)_平面図.jww`.
  - Kết quả: trục 2554–2564 / 2757–2762 mm (ghi 2560 / 2760), khổ A2; 78–296 dòng chữ mỗi trang (trước 50–192),
    22–67 kích thước, trang 1 nhận đủ 18 bóng trục.
- Nét chữ gốc **không bị xoá**: chỉ nét nằm trong khung từng ký tự OCR đọc được mới chuyển sang layer **0-F
  `文字線(OCR前)`**, layer này **ẩn** sẵn trong JWW (bật lên để đối chiếu). DXF: layer `OCR_GLYPH` tắt.

## Bản EXE (gửi sang máy khác)

Máy nhận **không cần cài Python**. Windows 10/11 64-bit.

- **Gửi**: file `dist\PDF-to-JWW-v2.0-win64.zip`.
- **Máy nhận**: giải nén ZIP vào đâu cũng được (vd `D:\PDF to JWW`), nhấp đúp **`PDF to JWW.exe`**.
  Muốn có biểu tượng ngoài màn hình: **Công cụ → Tạo lối tắt trên Desktop**.
- Lần đầu mở, Windows có thể hiện "Windows đã bảo vệ PC của bạn" (SmartScreen) vì file EXE chưa được ký số:
  bấm **Thông tin thêm → Vẫn chạy**.
- Thiết lập (ngôn ngữ, tuỳ chọn, giao diện tối…) lưu riêng trên từng máy (`%APPDATA%\PDF2JWW`).
- Bản EXE không tự cập nhật thư viện như khi chạy bằng Python; muốn cập nhật thì build lại.
- Dòng lệnh vẫn dùng được: `"PDF to JWW.exe" --cli <file.pdf> -o <thư mục>` (không hiện chữ ra màn hình,
  xem kết quả trong thư mục xuất).

**Build lại** (trên máy có Python và các thư viện): `python build_exe.py` → thư mục `dist\PDF to JWW\` và file ZIP.
Script dùng PyInstaller, gắn icon và thông tin phiên bản vào EXE, kèm file mẫu JWW, icon, README, giao diện
`sv-ttk` và thư viện kéo thả; bỏ các thư viện không dùng (scipy, matplotlib…) để gói nhẹ.

## Dòng lệnh

```bash
python app.py --cli "PDF test" -o out -s 200
```

Các tuỳ chọn: `-s 200` (bỏ qua tự nhận tỉ lệ), `-f dxf` (xuất DXF thay vì JWW), `--dxf-version R12` (mặc định R2000 – thông dụng nhất),
`-p "1-3,5"` (chọn trang), `--merge-pages`, `--no-merge-dashes`, `--no-calibrate`, `--no-merge-text`,
`--no-text`, `--no-fill`, `--explode`, `--font msmincho.ttc`, `--pens 2,4,6` (線色 theo độ dày),
`--page-scale "1=40,2-6=30,7=5"` (tỉ lệ riêng từng trang), `--length-factor 1.4436` (hệ số in cho mọi trang),
`--no-ocr` (không nhận lại chữ đã thành nét),
`--no-title-name`, `--translate-pdf my` (không chuyển đổi: ghi PDF đã dịch `<tên>_my.pdf`; `vi`, `en`, `id`, `my`,
`tl`, `th`, `km`, `lo`, `ne`, `hi`, `bn`, `si`, `mn`, `uz`, `zh-CN`, `zh-TW`, `ko`, `pt`, `es`; dùng được với `-o`, `-p`).
`--merge-jww gop.jww a.jww b.jww …` (không chuyển đổi: gộp các file JWW theo thứ tự thành `gop.jww`),
`--merge-pdf gop.pdf a.pdf b.pdf anh.jpg …` (không chuyển đổi: gộp PDF / ảnh theo thứ tự thành `gop.pdf`, mỗi file một
mục lục; thư mục: mọi PDF trong đó theo tên).
`--print-pdf merge` (không chuyển đổi: in các file JWW ra PDF, tự khớp bản vẽ: `file` mỗi file một PDF, `sheet` mỗi bản
vẽ một PDF, `merge` gộp thành một PDF; `-o` thư mục ra – với `merge` là tên file `.pdf`; mặc định thư mục `PDF` cạnh file
đầu; `--paper A3` khổ giấy, `--print-area frame|paper|all` vùng in, `--fit` vừa khít trang, `--color` in màu theo màu bút in của file, `--jwf` bút in: mặc định `builtin` =
CHECK(白赤4）.JWF tích hợp sẵn, `file` = theo bảng bút in trong từng file JWW, hoặc đường dẫn một file JWF), vd
`python app.py --cli "jww test" --print-pdf merge --paper A3 -o bo_ban_ve.pdf`.
Sửa PDF (không chuyển đổi; file ra cạnh file gốc hoặc vào `-o`, file gốc không bị sửa; thư mục: mọi PDF):
`--compress-pdf medium` (`light` / `medium` / `strong` → `<tên>_nen.pdf`), `--split-pdf each` (`each`, `every:4`, `toc`
hoặc khoảng trang `"1-3,4-10,11-"` → thư mục `<tên>_tach`), `--number-pages` hoặc `--number-pages "P.{n}"`
(→ `<tên>_sotrang.pdf`), `--stamp-pdf 承認` (dấu ngày 日付印 ngày hôm nay góc trên phải → `<tên>_dau.pdf`;
`--stamp-kind box` khung chữ, `--stamp-kind name` dấu tên tròn 認印 (vd `--stamp-pdf クオン --stamp-kind name`),
`--stamp-kind name_h` dấu tên chữ ngang, `--stamp-kind watermark` chữ chìm chéo trang; `--stamp-pdf` là tên một dấu đã
lưu thì dùng đúng dấu đó, kể cả dấu tạo từ Excel; con dấu đóng xong vẫn mở cửa sổ Ghi chú để dời / sửa / xoá được); `-p "2-"` chỉ đánh số / đóng dấu các trang
đó; `--pdf-to-image png` (`png` / `jpg` / `tif`, `--dpi 300`, `--gray` → thư mục `<tên>_anh` hoặc `-o`),
`--tables-xlsx` (bảng kẻ ô → `<tên>_bang.xlsx`). `--find "H-300x150"`: tìm chữ trong các file PDF / JWW / DXF, in
`file  trang  dòng chữ` từng chỗ và tổng số (mã thoát 1 nếu không thấy). Xem đủ bằng `python app.py --cli -h`.

Chú ý: phải có `--cli`; `python app.py <file>` (không có `--cli`) mở giao diện với file đó.

## Độ chính xác

- Toạ độ PDF vẽ qua máy in thường được làm tròn theo bước 1/600 inch (0,042 mm trên giấy), tức ±4 mm kích thước thật
  ở 1/200. Chương trình không làm sai lệch thêm; tâm đường tròn được khớp từ nhiều điểm nên chính xác hơn.
- Nếu PDF bị in lệch tỉ lệ, tuỳ chọn **Hiệu chỉnh độ dài** sửa được khi lệch từ 0,1 % trở lên.
- Trang không nhận được tỉ lệ (bìa, ghi chú, bảng – để 1:1) thì không hiệu chỉnh. Bản in thu nhỏ / phóng to nhiều
  chỉ được nhận khi hệ số đúng kiểu đổi khổ giấy (√2ⁿ: A2 in ra A3 ×1,41, A1 in ra A3 ×2…, lệch thêm ≤ 6 % do in
  "vừa trang"). Trước đây những con số tình cờ khớp với nét làm cả trang bị co / giãn vô lý (×0,54, ×2,6, ×3,1 – khổ
  giấy nhảy lên A0).

## Giới hạn

- PDF scan không có nét vector: không vẽ lại được nét – chỉ chèn ảnh (JWW: file BMP + `^@BM`, DXF R2000+: IMAGE).
- Khối (ブロック) trong PDF chỉ còn là nét và chữ thường, vì PDF không lưu thông tin này.
- Kích thước chỉ được nhận khi chữ số nằm song song, sát đường kích thước và độ dài khớp số đo; vài kích thước ở mép
  (vd `255`, `150`) chưa nhận được. JWW gắn thuộc tính 寸法 như khi vẽ kích thước thường trong Jw_cad.
- Nét đứt chỉ được gộp khi các gạch đều nhau; gạch rất ngắn trên đường xiên được giữ nguyên từng đoạn.
  Kiểu nét Jw_cad dùng mẫu gạch của Jw_cad, nên khoảng gạch có thể khác PDF một chút.
- Chữ có font được nhúng dưới dạng nét vẽ (outline) sẽ ra dạng đường, không phải chữ.
- **OCR** (PDF chữ đã thành nét) đọc đúng gần hết số và phần lớn chữ Nhật, nhưng vẫn còn chữ sai/thiếu (vd `受電盤国`,
  `月同縁` thay vì 胴縁, `L瓦D表示…`, ký hiệu `φ` đứng riêng, một số ký tự đơn lẻ) – cần soát lại trong Jw_cad. Ký tự OCR
  bỏ sót vẫn giữ nét gốc nên không mất chữ, nhưng có thể nằm chồng lên chữ OCR. Cần OCR tiếng Nhật của Windows
  (có sẵn trên Windows tiếng Nhật; máy khác: Cài đặt → Thời gian và ngôn ngữ → Ngôn ngữ → thêm 日本語); không có thì
  trang được chuyển như trước (chữ là nét) và có thể đặt tỉ lệ / hệ số in bằng tay như bên trên.
- Khung bản vẽ = các nét dài ≥ 70 % bản vẽ nằm sát mép. Khung tên chỉ nhận được khi trong đó có ít nhất hai nhãn
  quen thuộc (SCALE, DATE, NO, TITLE, 図面名, 図番, 縮尺…) và có nét ngang phía trên chạy tới mép phải khung;
  khung tên đặt dọc bên phải bản vẽ có thể chỉ nhận được một phần.
- Kích thước vẫn là nét + chữ có thuộc tính 寸法, không phải 寸法図形: trong 123 file JWW trên máy không file nào dùng
  寸法図形 nên giữ cách vẽ quen thuộc.

## Tệp

- `gui.py`: giao diện (danh sách file, duyệt trang, xem trước, chuyển đổi, menu, giao diện sáng/tối)
- `icon.py`: vẽ icon `app.ico` / `app.png`
- `build_exe.py`: đóng gói bản EXE + ZIP để gửi sang máy khác (PyInstaller)
- `ocr.py`: nhận lại chữ đã bị in thành nét bằng OCR của Windows
- `i18n.py`: ngôn ngữ hiển thị (tiếng Việt / tiếng Nhật / tiếng Anh) – bảng dịch tiếng Nhật và tiếng Anh
- `pdfview.py`: khung xem PDF/JWW/kết quả/chồng hình – phóng to, di chuyển, đo khoảng cách/diện tích/góc có bắt điểm
- `app.py`: dòng lệnh, chọn bộ chuyển theo loại file, tự cài/cập nhật thư viện
- `converter.py`: lõi chuyển PDF (PyMuPDF đọc PDF, ezdxf dựng bản vẽ)
- `refine.py`: gộp nét đứt, nhận tỉ lệ, hiệu chỉnh độ dài, gộp chữ, đọc khung tên
- `semantic.py`: nhận kích thước, bóng trục; chia layer theo loại
- `jww.py`: đọc/ghi định dạng JWW (theo jwwlib của LibreCAD; đọc rồi ghi lại 122 file JWW thật cho ra đúng từng byte)
- `jww_export.py`: bản vẽ (từ PDF) → JWW
- `jww_import.py`: JWW → DXF
- `jww_view.py`: vẽ file JWW thành trang PDF để xem / đo trong khung xem (và cho in PDF)
- `jww_print.py`: in JWW ra PDF hàng loạt – nhận khung bản vẽ, khổ giấy, tỉ lệ, mỗi file / mỗi bản vẽ / gộp
- `jwf.py`: đọc file môi trường Jw_cad (*.JWF) – màu, độ dày nét in, điểm thực để in JWW ra PDF như Jw_cad
- `print_ui.py`: hộp thoại In JWW ra PDF (Ctrl+P) – danh sách file, xem trước vùng in
- `jww_merge.py`: gộp nhiều file JWW thành một (mỗi bản vẽ một ô, giữ tỉ lệ, nhóm layer, layer)
- `pdf_merge.py`: gộp nhiều file PDF / ảnh thành một PDF (chép trang nguyên vẹn, mục lục theo tên file)
- `pdf_edit.py`: sửa PDF – sắp xếp / xoay / xoá / chèn trang, trích, tách, đánh số trang, đóng dấu, giảm dung lượng,
  đặt / gỡ mật khẩu, xuất trang ra ảnh
- `pdf_editor_ui.py`: cửa sổ Sửa trang (ảnh thu nhỏ, kéo thả, hoàn tác) và hộp thoại Công cụ PDF (có xem trước con dấu)
- `updater.py`: cập nhật phiên bản mới từ GitHub Releases (kiểm tra, tải, chép đè khi chương trình đóng)
- `bugreport.py`: nhật ký lỗi, gửi báo lỗi (hoặc lưu ZIP), nhắc khi bản mới sửa lỗi đã báo
- `tools/bug_report_receiver.gs`: nơi nhận báo lỗi (Google Apps Script – Drive, bảng tính, email)
- `stamp_lib.py`: dấu đã lưu (`%APPDATA%\PDF2JWW\stamps.json`) – dùng chung cho Đóng dấu, Ghi chú, dòng lệnh
- `excel_stamp.py`: tạo con dấu từ file Excel (Excel chạy ẩn xuất từng trang tính ra PDF vector, cắt sát nét)
- `pdf_markup.py`: vẽ ghi chú lên trang PDF – chữ, ký hiệu, khung, mây sửa đổi, mũi tên, nét tay, tô màu (Multiply),
  bút dạ quang, ảnh chữ ký (bỏ nền trắng), dấu; đọc lại / thay lớp ghi chú đã lưu (sửa lại được sau khi lưu)
- `markup_ui.py`: cửa sổ Ghi chú, ký hiệu, tô màu (Ctrl+G)
- `pdf_tables.py`: bảng kẻ ô trong PDF → Excel (.xlsx ghi trực tiếp, ô gộp, số)
- `pdf_search.py`: tìm chữ trong PDF / JWW / DXF (so khớp toàn cỡ = nửa cỡ, bỏ dấu cách; vị trí để tô sáng)
- `search_ui.py`: hộp thoại Tìm chữ (Ctrl+F)
- `jw_embed.py`: xem bằng chính Jw_cad – gắn cửa sổ Jw_win.exe vào khung xem
- `doctrans.py`: trang tài liệu / sách scan – OCR cả trang, gộp dòng thành đoạn văn, cỡ chữ vừa khung đoạn
- `translate.py`: dịch chữ bản vẽ bằng Google Dịch + từ điển thuật ngữ kết cấu (các ngôn ngữ khác qua tiếng Anh, kiểm tra bằng dịch ngược); PDF đã dịch, bản dịch phủ lên khung xem
- `dxf_to_jww.py`: DXF → JWW
- `jww_template.jww`: header mẫu cho file JWW
- `PDF to DXF.bat`: chạy nhanh trên Windows

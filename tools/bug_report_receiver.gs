/**
 * Nơi nhận báo lỗi của ZCAD (PDF ⇄ JWW / DXF) – Google Apps Script web app, chạy bằng tài khoản Google của người phát triển.
 *
 * Mỗi báo lỗi gửi từ chương trình (Trợ giúp → Gửi báo lỗi…):
 *   - file ZIP (nhật ký lỗi, ảnh chụp cửa sổ, file đính kèm) lưu vào thư mục Google Drive "ZCAD – Báo lỗi"
 *   - một dòng trong bảng tính "ZCAD – Báo lỗi" (cùng thư mục) – cột Trạng thái để tự đánh dấu đã sửa
 *   - một email gửi về chính tài khoản này
 * Không có mật khẩu / token nào trong chương trình: ai có bản chương trình đều gửi được, nên có giới hạn số báo lỗi
 * mỗi giờ và dung lượng mỗi báo lỗi.
 *
 * CÀI ĐẶT (một lần, khoảng 5 phút):
 *   1. Mở https://script.google.com → Dự án mới (New project) → xoá nội dung có sẵn, dán toàn bộ file này → Lưu.
 *   2. Chọn hàm "setup" ở thanh trên → Chạy (Run) → Xem xét quyền (Review permissions) → chọn tài khoản →
 *      Nâng cao (Advanced) → Đi tới … (không an toàn) → Cho phép (Allow).
 *      Bạn sẽ nhận email "Nơi nhận báo lỗi đã sẵn sàng".
 *   3. Triển khai (Deploy) → Tùy chọn triển khai mới (New deployment) → biểu tượng bánh răng → Ứng dụng web (Web app)
 *      - Thực thi với tư cách (Execute as): Tôi (Me)
 *      - Người có quyền truy cập (Who has access): Bất kỳ ai (Anyone)
 *      → Triển khai (Deploy) → chép "URL ứng dụng web" (…/exec).
 *   4. Đưa URL đó vào REPORT_URL trong bugreport.py rồi phát hành bản mới.
 * Sửa file này sau này: Triển khai → Quản lý các bản triển khai → sửa (bút chì) → Phiên bản: Phiên bản mới → Triển
 * khai – URL giữ nguyên.
 */

var APP = 'PDF2JWW';                        // mã chương trình trong báo lỗi (giữ nguyên)
var TITLE = 'ZCAD';
var NAME = 'ZCAD – Báo lỗi';
var MAX_PER_HOUR = 30;                      // quá số này trong một giờ: từ chối (chống gửi tràn)
var MAX_PER_DAY = 80;                       // Gmail thường gửi được ~100 email / ngày
var MAX_BYTES = 30 * 1024 * 1024;           // một báo lỗi (JSON, ZIP base64)
var HEADER = ['Thời gian', 'Mã', 'Phiên bản', 'Người báo', 'Mô tả', 'Lỗi gần nhất', 'Số lỗi', 'Windows', 'Mã máy',
              'File ZIP', 'Trạng thái'];

function doPost(e) {
  try {
    if (!e || !e.postData || !e.postData.contents) return reply_({ok: false, error: 'empty'});
    if (e.postData.length > MAX_BYTES) return reply_({ok: false, error: 'too large'});
    var r = JSON.parse(e.postData.contents);
    if (r.app !== APP || !/^ERR-[0-9A-Z]{5}$/.test(String(r.id || ''))) return reply_({ok: false, error: 'bad report'});
    if (!allow_()) return reply_({ok: false, error: 'busy – thử lại sau'});
    var saved = store_(r);
    mail_(r, saved);
    return reply_({ok: true, id: r.id});
  } catch (err) {
    console.error(err);
    return reply_({ok: false, error: String(err && err.message || err)});
  }
}

/** Mở URL …/exec trên trình duyệt: kiểm tra web app đang chạy. */
function doGet() {
  return reply_({ok: true, app: APP});
}

/** Chạy một lần từ trình soạn thảo: cấp quyền, tạo thư mục + bảng tính, gửi email thử. */
function setup() {
  var folder = folder_();
  var ss = sheet_().getParent();
  MailApp.sendEmail(owner_(), '[' + TITLE + '] Nơi nhận báo lỗi đã sẵn sàng',
                    'Báo lỗi sẽ được lưu ở:\n- Thư mục: ' + folder.getUrl() + '\n- Bảng tính: ' + ss.getUrl() +
                    '\n\nBước tiếp theo: Triển khai → Tùy chọn triển khai mới → Ứng dụng web.');
  Logger.log('Thư mục: ' + folder.getUrl());
  Logger.log('Bảng tính: ' + ss.getUrl());
}

function store_(r) {
  var lock = LockService.getScriptLock();
  lock.waitLock(30000);
  try {
    var fileUrl = '';
    if (r.zip_b64) {
      var blob = Utilities.newBlob(Utilities.base64Decode(r.zip_b64), 'application/zip',
                                   r.id + ' v' + clip_(r.version, 20) + '.zip');
      fileUrl = folder_().createFile(blob).getUrl();
    }
    var sh = sheet_();
    sh.appendRow([new Date(), r.id, clip_(r.version, 20), cell_(r.name, 200), cell_(r.description, 5000),
                  cell_(r.error, 500), Number(r.errors) || 0, clip_(r.os, 120), clip_(r.machine, 20), fileUrl, 'Mới']);
    return {fileUrl: fileUrl, sheetUrl: sh.getParent().getUrl()};
  } finally {
    lock.releaseLock();
  }
}

function mail_(r, saved) {
  var subject = '[' + TITLE + '] ' + r.id + ' – v' + clip_(r.version, 20) + ' – ' +
                clip_(String(r.error || r.description || 'báo lỗi').split('\n')[0], 90);
  var body = String(r.text || '') +
             '\n\nFile ZIP: ' + (saved.fileUrl || '(không có)') +
             '\nBảng tính: ' + saved.sheetUrl +
             (r.log ? '\n\n--- Nhật ký lỗi ---\n' + clip_(r.log, 20000) : '');
  MailApp.sendEmail({to: owner_(), subject: subject, body: clip_(body, 60000), name: NAME});
}

function allow_() {
  var cache = CacheService.getScriptCache();
  var now = new Date();
  var hourKey = 'h' + Utilities.formatDate(now, 'UTC', 'yyyyMMddHH');
  var dayKey = 'd' + Utilities.formatDate(now, 'UTC', 'yyyyMMdd');
  var h = Number(cache.get(hourKey) || 0), d = Number(cache.get(dayKey) || 0);
  if (h >= MAX_PER_HOUR || d >= MAX_PER_DAY) return false;
  cache.put(hourKey, String(h + 1), 3700);
  cache.put(dayKey, String(d + 1), 21600);  // bộ nhớ tạm giữ tối đa 6 giờ
  return true;
}

function folder_() {
  var props = PropertiesService.getScriptProperties();
  var id = props.getProperty('folder');
  if (id) {
    try {
      var f = DriveApp.getFolderById(id);
      if (!f.isTrashed()) return f;
    } catch (err) {}
  }
  var folder = DriveApp.createFolder(NAME);
  props.setProperty('folder', folder.getId());
  return folder;
}

function sheet_() {
  var props = PropertiesService.getScriptProperties();
  var id = props.getProperty('sheet');
  if (id) {
    try {
      if (!DriveApp.getFileById(id).isTrashed()) return SpreadsheetApp.openById(id).getSheets()[0];
    } catch (err) {}
  }
  var ss = SpreadsheetApp.create(NAME);
  DriveApp.getFileById(ss.getId()).moveTo(folder_());
  var sh = ss.getSheets()[0];
  sh.appendRow(HEADER);
  sh.setFrozenRows(1);
  sh.getRange(1, 1, 1, HEADER.length).setFontWeight('bold');
  sh.setColumnWidth(5, 360);
  sh.setColumnWidth(6, 300);
  props.setProperty('sheet', ss.getId());
  return sh;
}

function owner_() {
  return Session.getEffectiveUser().getEmail();
}

function clip_(s, n) {
  s = String(s == null ? '' : s);
  return s.length > n ? s.slice(0, n) + '…' : s;
}

/** Chữ vào ô bảng tính: không để thành công thức (=, +, -, @ ở đầu). */
function cell_(s, n) {
  s = clip_(s, n);
  return /^[=+\-@]/.test(s) ? "'" + s : s;
}

function reply_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}

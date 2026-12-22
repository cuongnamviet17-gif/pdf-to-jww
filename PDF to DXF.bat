@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem Tự cập nhật PyMuPDF + ezdxf lên bản mới nhất (bỏ qua nếu không có mạng), rồi mở giao diện.
rem Có thể kéo thả file/thư mục PDF vào file .bat này.
start "" pythonw app.py --update %*

# Antigravity Stop Hook 音效目录

- `done/`：任务正常完成时播放的提示音（放多个音频文件时会随机轮播；目录为空时回退到 `/usr/share/sounds/freedesktop/stereo/complete.oga`）。
- `error/`：任务异常结束或触发上限时播放的提示音（可选；目录为空时依次回退到 `done/` 或 `/usr/share/sounds/freedesktop/stereo/dialog-warning.oga`）。

支持格式：`.wav`、`.ogg`、`.oga`、`.mp3`、`.flac`、`.m4a`、`.opus`、`.aiff`、`.aac`、`.webm`（忽略以 `.` 开头的隐藏文件）。

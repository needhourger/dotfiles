#!/usr/bin/env bash

# 定义系统内核文件路径
TARGET_FILE="/sys/firmware/acpi/platform_profile"

# 默认安全降级状态
PROFILE="unknown"

# 1. 检查文件是否存在且普通用户可读
if [ -r "$TARGET_FILE" ]; then
    # 2. 使用 Bash 内置 read 读取第一行（无视换行符，比 cat 性能更高）
    read -r FILE_CONTENT < "$TARGET_FILE"
    
    # 3. 使用 Bash 内置参数展开清理首尾空格/空白字符（避免每次 fork tr 子进程）
    CLEANED_PROFILE="${FILE_CONTENT//[[:space:]]/}"
    
    # 4. 如果内容不为空，则赋值给变量
    if [ -n "$CLEANED_PROFILE" ]; then
        PROFILE="$CLEANED_PROFILE"
    fi
fi

# 5. 使用 printf 稳定输出标准 JSON 字符串
# text: 输出当前模式名称（供 format 默认回退，且避免空 text 被隐藏）
# alt: 供 Waybar format-icons 匹配图标，并在 tooltip-format 中通过 {alt} 展示
# class: 供 style.css 通过 #custom-powermode.<profile> 匹配状态样式
printf '{"text": "%s", "alt": "%s", "class": "%s"}\n' "$PROFILE" "$PROFILE" "$PROFILE"

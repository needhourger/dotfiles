#!/usr/bin/env bash

# 定义系统内核文件路径
TARGET_FILE="/sys/firmware/acpi/platform_profile"

# 默认安全降级状态
PROFILE="unknown"

# 1. 检查文件是否存在且普通用户可读
if [ -r "$TARGET_FILE" ]; then
    # 2. 使用 Bash 内置 read 读取第一行（无视换行符，比 cat 性能更高）
    read -r FILE_CONTENT < "$TARGET_FILE"
    
    # 3. 清理可能存在的首尾空格/特殊字符
    CLEANED_PROFILE=$(echo "$FILE_CONTENT" | tr -d '[:space:]')
    
    # 4. 如果内容不为空，则赋值给变量
    if [ -n "$CLEANED_PROFILE" ]; then
        PROFILE="$CLEANED_PROFILE"
    fi
fi

# 5. 使用 printf 稳定输出绝对标准的 JSON 字符串
# text: 留空，因为你只想显示图标 (format: {icon})
# alt: 必须输出，Waybar 的 {icon} 强依赖这个字段来做 key 匹配
# profile: 自定义字段，用于在 tooltip 中展示纯文本模式名称
printf '{"text": "%s", "alt": "%s", "class": "%s"}\n' "$PROFILE" "$PROFILE"  "$PROFILE"

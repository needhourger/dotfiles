#!/bin/bash

TYPE=$1   # volume / mute / mic / brightness
ACTION=$2 # up / down / toggle

# Unique tag to prevent notification stacking (updates the same window instead)
TAG="swaync_osd"
# OSD timeout in milliseconds
TIMEOUT=1500

case "$TYPE" in
    volume)
        # 1. Adjust volume (capped at 100% to protect speakers)
        if [ "$ACTION" == "up" ]; then
            wpctl set-volume -l 1.0 @DEFAULT_AUDIO_SINK@ 5%+
        elif [ "$ACTION" == "down" ]; then
            wpctl set-volume @DEFAULT_AUDIO_SINK@ 5%-
        fi
        
        # 2. Get current status
        VOLUME_STR=$(wpctl get-volume @DEFAULT_AUDIO_SINK@)
        
        # Check if muted (wpctl outputs '[MUTED]' when muted)
        if echo "$VOLUME_STR" | grep -q "MUTED"; then
            VALUE=0
            ICON="audio-volume-muted"
            TITLE="Volume (Muted)"
        else
            # Extract volume float and convert to integer percentage (e.g., 0.50 -> 50)
            VALUE=$(echo "$VOLUME_STR" | awk '{print int($2 * 100 + 0.5)}')
            if [ "$VALUE" -lt 33 ]; then ICON="audio-volume-low"
            elif [ "$VALUE" -lt 66 ]; then ICON="audio-volume-medium"
            else ICON="audio-volume-high"; fi
            TITLE="Volume"
        fi
        ;;

    mute)
        # Toggle audio sink mute status
        if [ "$ACTION" == "toggle" ]; then
            wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle
        fi
        
        VOLUME_STR=$(wpctl get-volume @DEFAULT_AUDIO_SINK@)
        if echo "$VOLUME_STR" | grep -q "MUTED"; then
            VALUE=0
            ICON="audio-volume-muted"
            TITLE="Volume (Muted)"
        else
            VALUE=$(echo "$VOLUME_STR" | awk '{print int($2 * 100 + 0.5)}')
            ICON="audio-volume-high"
            TITLE="Volume"
        fi
        ;;

    mic)
        # Toggle microphone mute status
        if [ "$ACTION" == "toggle" ]; then
            wpctl set-mute @DEFAULT_AUDIO_SOURCE@ toggle
        fi
        
        MIC_STR=$(wpctl get-volume @DEFAULT_AUDIO_SOURCE@)
        if echo "$MIC_STR" | grep -q "MUTED"; then
            VALUE=0
            ICON="microphone-sensitivity-muted"
            TITLE="Microphone (Muted)"
        else
            VALUE=$(echo "$MIC_STR" | awk '{print int($2 * 100 + 0.5)}')
            ICON="microphone-sensitivity-high"
            TITLE="Microphone (Active)"
        fi
        ;;
        
    brightness)
        # Adjust backlight brightness
        if [ "$ACTION" == "up" ]; then
            brightnessctl set +5%
        elif [ "$ACTION" == "down" ]; then
            brightnessctl set 5%-
        fi
        
        # Extract brightness percentage
        VALUE=$(brightnessctl info | grep -oP '\(\K[0-9]+(?=%\))')
        ICON="display-brightness"
        TITLE="Brightness"
        ;;
esac

# Send the payload to SwayNC via notify-send
# -h string:desktop-entry:osd hooks into your style.css custom class
notify-send "$TITLE: ${VALUE}%" \
    -h string:x-canonical-private-synchronous:"$TAG" \
    -h int:value:"$VALUE" \
    -h string:desktop-entry:osd \
    -i "$ICON" \
    -t "$TIMEOUT"


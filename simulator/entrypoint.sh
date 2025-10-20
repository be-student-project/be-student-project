#!/bin/sh
set -e
EQUIP="${EQUIP:-3}"
INTERVAL="${INTERVAL:-1.0}"
exec python main.py --equip "$EQUIP" --interval "$INTERVAL"

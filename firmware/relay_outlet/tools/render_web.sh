#!/bin/sh
# Render the web page (with the mock device's simulated data) to the README images:
#   docs/web-desktop.png   1180 px wide
#   docs/web-phone.png     390 px wide, 2x pixel density
# Needs Google Chrome. The page height is measured first, then
# the screenshot is taken at exactly that height.
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
DOCS="$HERE/../../../docs"
CHROME="${CHROME:-/Applications/Google Chrome.app/Contents/MacOS/Google Chrome}"
PORT=8799

python3 "$HERE/mock_device.py" $PORT >/dev/null 2>&1 &
MOCK=$!
trap 'kill $MOCK 2>/dev/null' EXIT
sleep 1

measure() { # width -> page height
    "$CHROME" --headless=new --disable-gpu --virtual-time-budget=8000 --window-size="1200,900" \
        --dump-dom "http://localhost:$PORT/measure?w=$1" 2>/dev/null | sed -n 's/.*H=\([0-9]*\).*/\1/p'
}

# Desktop: the window is the page.
H=$(measure 1180)
[ -n "$H" ] || { echo "could not measure the page" >&2; exit 1; }
"$CHROME" --headless=new --disable-gpu --hide-scrollbars --virtual-time-budget=6000 \
    --window-size="1180,$H" --screenshot="$DOCS/web-desktop.png" "http://localhost:$PORT/" >/dev/null 2>&1
echo "web-desktop.png: 1180 x $H px"

# Phone: the page laid out 390 px wide in a frame, enlarged to fill a 500 px
# window (the narrowest a headless window goes); the scale factor makes the
# image 780 px wide, i.e. 2 image pixels per phone pixel.
W=390
WIN=500
H=$(measure $W)
[ -n "$H" ] || { echo "could not measure the page" >&2; exit 1; }
"$CHROME" --headless=new --disable-gpu --hide-scrollbars --virtual-time-budget=6000 \
    --force-device-scale-factor=1.56 --window-size="$WIN,$((H * WIN / W + 1))" \
    --screenshot="$DOCS/web-phone.png" "http://localhost:$PORT/frame?w=$W&h=$H&win=$WIN" >/dev/null 2>&1
echo "web-phone.png: $W x $H px at 2x"

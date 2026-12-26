Client-area-only event panel captures from 2026-12-17 (1024x561 after removing the
13px Windows title bar), containing no account identifiers or UIDs:

- `rongguang_cards_20261217.png`: Horizontal 7-day card check-in layout (`荣光议程`),
  with days `01`–`02` claimed (dimmed + check), day `03` claimable (orange-gold glow),
  and days `04`–`07` locked.
- `huixiang_list_20261217.png`: Vertical milestone check-in list (`回响计划`), with
  day `03` showing an active red `领取` button and days `04`–`07` showing `未达成`.

Tests exercise real PP-OCRv6 plus OpenCV visual signals (sidebar exclamation badge,
calendar icon, bright selected highlight bar, glowing card detection, and negative
dimmed/desaturated guards) against these captures.

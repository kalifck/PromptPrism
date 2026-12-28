# farm

Runs a small 3D-print farm: reads G-code, quotes jobs, plans printers, keeps the books.

- `farm/gcode`: read and change G-code
- `farm/quoting`: prices
- `farm/queue`: job states and printer planning
- `farm/store`: files on disk
- `farm/notify`: messages to customers
- `farm/reports`: what people read
- `docs`: rules other people rely on

Tests: `python -m pytest`

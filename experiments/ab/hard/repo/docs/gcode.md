# G-code we accept

- All lengths inside the program are millimetres, feed rates are mm per minute.
- `G92` sets the current position without moving.
- Filament use is net: a retraction and its return cancel out.
- Extruding means that a move pushes filament out. Travel moves do not count towards the printed size.

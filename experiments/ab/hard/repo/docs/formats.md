# Files

- Jobs: one JSON object per line. People keep these for years, so old files must always load.
- Spools: one JSON object, name to grams left.
- Config: a JSON object. Every key is optional. An unknown discount or channel is an error, because it is usually a typo.
- CSV export: read by the accounting program by position. New columns go at the end.

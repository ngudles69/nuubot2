# Abbreviations

Use these abbreviations consistently in code, schemas, notebooks, and wiki when
a short name is clearer than the full word.

## Rule

- Use an abbreviation only when it is listed here.
- Get user agreement before adding a new abbreviation.
- Document the abbreviation here before using it in code, schema, notebooks, or
  wiki.
- Do not invent one-off abbreviations in local code.

## Standard Names

| Abbrev | Meaning | Standard use |
| --- | --- | --- |
| `acct` | account | general short name |
| `acct_id` | account id | account key |
| `mgr` | manager | general short name |
| `botmgr` | bot manager | `BotManager` instance name |
| `sweepmgr` | sweep manager | `SweepManager` instance name |
| `pos` | position | general short name |
| `pos_id` | position id | position key when using short form |
| `seq` | sequence | sequence value/table |
| `cfg` | config | local variable only when obvious |
| `db` | database | file/path/local variable |
| `tbl` | table | local variable only when obvious |
| `ts` | timestamp | timestamp field suffix |
| `_us` | microseconds | timestamp or duration field suffix |
| `_ms` | milliseconds | timestamp or duration field suffix |
| `_s` | seconds | timestamp or duration field suffix |
| `pt` | performance timing | local performance timing marker prefix |
| `stime` | start time | local timing variable |
| `etime` | end time | local timing variable |
| `ctx` / `Ctx` | context | local variable / class suffix |
| `IdCtx` | id context | small dataclass carrying IDs/config |
| `recon` | reconcile | general short name |

## Time Fields

- Use UTC for stored timestamps.
- Use `_us` for microsecond market-data timestamps.
- Use `_ms` for millisecond timestamps and durations.
- Use `_s` for seconds.
- If an external library requires microseconds or nanoseconds, keep that suffix
  local to the adapter boundary and document why.

## ID Naming

- DB primary keys use explicit `<thing>_id`, for example `bot_id`,
  `sweep_id`, `position_id`, `order_id`, and `fill_id`.
- References use the same explicit `<thing>_id` name.
- Python objects may expose `self.id` internally when it is the object's own ID.
- Do not rename DB primary keys to bare `id` unless the schema rule changes.

## Exchange IDs

| Name | Meaning | Source |
| --- | --- | --- |
| `oid` | order id | exchange-provided |
| `cloid` | client order id | app/client-provided |
| `tid` | trade id | exchange-provided |

## Table Class Names

Table row classes keep explicit names:

| Table | Class |
| --- | --- |
| `account` | `AccountRow` |
| `position` | `PositionRow` |
| `order` | `OrderRow` |
| `fill` | `FillRow` |

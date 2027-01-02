"""A copy of the database every night, read again before it counts, and the way to put it back.

    P=/opt/homebrew/opt/python@3.12/bin/python3.12
    $P ops/macos/nightly_backup.py                       makes one now, and reads it again to the end
    $P ops/macos/nightly_backup.py last                  the age of the last one, and what it holds
    $P ops/macos/nightly_backup.py install               one every night at 4:30, and a first one right away
    $P ops/macos/nightly_backup.py remove                no more of them; the copies stay
    $P ops/macos/nightly_backup.py restore FILE          what would change; touches nothing
    $P ops/macos/nightly_backup.py restore FILE --write  puts it back, all of it or nothing

Ends with OK, or with STOP and what to do. It needs one line of apps/api/.env, DATABASE_URL, and
nothing else of the version online: no package, no service, no migration.

The copies hold the addresses of customers. They stay on this Mac, readable by this account only,
and each goes after 28 days, once a newer one is good: nothing of a closed account stays longer than
the privacy page says. The open sessions are left out: they are keys, and after a restore people only
sign in again.
"""

from __future__ import annotations

import os
import plistlib
import re
import signal
import subprocess
import sys
import tempfile
import time
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

HOME = Path.home()
SETTINGS = Path(os.environ.get("CF_REPO", HOME / "clipfactory-prod")) / "apps/api/.env"
COPIES = Path(os.environ.get("CF_STATE", HOME / "clipfactory-state")) / "backups"
PG = Path(os.environ.get("CF_PG", "/opt/homebrew/opt/postgresql@17/bin"))
LABEL = os.environ.get("CF_BACKUP_LABEL", "com.clipfactory.backup")
AGENT = HOME / "Library/LaunchAgents" / f"{LABEL}.plist"
LOG = HOME / "Library/Logs/ClipFactory/backup.log"
SERVICES = ("com.clipfactory.worker", "com.clipfactory.api")  # both write; in the order they stop
TOO_OLD_HOURS = 26
KEEP_DAYS = 28  # the privacy page promises a month at most after an account is closed

SESSIONS = ("auth.sessions", "auth.refresh_tokens", "auth.mfa_amr_claims", "auth.one_time_tokens",
            "auth.flow_state", "auth.audit_log_entries")
ACCOUNTS = ("auth.users", "auth.identities")
# What a good copy holds, and how many rows of it at least.
MUST_HOLD = {"auth.users": 1, "auth.identities": 0, "public.profiles": 1, "public.plan_definitions": 1,
             "public.subscriptions": 0, "public.credit_ledger": 0, "public.jobs": 0,
             "public.clips": 0, "public.stripe_events": 0}
SHOWN = {"auth.users": "comptes", "public.jobs": "vidéos", "public.clips": "clips",
         "public.credit_ledger": "lignes de solde", "public.subscriptions": "abonnements"}

COLUMNS = """
select n.nspname || '.' || c.relname, string_agg(a.attname, ',' order by a.attname)
  from pg_class c join pg_namespace n on n.oid = c.relnamespace join pg_attribute a on a.attrelid = c.oid
 where c.relkind in ('r', 'p')
   and (n.nspname = 'public' or n.nspname || '.' || c.relname in ('auth.users', 'auth.identities'))
   and a.attnum > 0 and not a.attisdropped and a.attgenerated = '' group by 1"""
# Links are not looked at while the rows go in: they all are at the end, before anything is kept.
LINKS_HOLD = """
do $$ declare link record; lost bigint; begin
  for link in select conrelid::regclass as child, confrelid::regclass as parent, conname,
                     (select string_agg(format('c.%I = p.%I', a.attname, b.attname), ' and ')
                        from unnest(conkey, confkey) k(mine, theirs)
                        join pg_attribute a on a.attrelid = conrelid and a.attnum = mine
                        join pg_attribute b on b.attrelid = confrelid and b.attnum = theirs) as same,
                     (select string_agg(format('c.%I is not null', a.attname), ' and ')
                        from unnest(conkey) mine
                        join pg_attribute a on a.attrelid = conrelid and a.attnum = mine) as said
                from pg_constraint where contype = 'f' and connamespace = 'public'::regnamespace
  loop
    execute format('select count(*) from %s c where %s and not exists (select 1 from %s p where %s)',
                   link.child, link.said, link.parent, link.same) into lost;
    if lost > 0 then raise exception '% lignes de % sans leur %', lost, link.child, link.parent; end if;
  end loop;
end $$;"""


class Stop(Exception):
    """It ends here. The message says what to do."""


def say(line: str) -> None:
    """A window that closes never stops the work halfway: the services must come back."""
    with suppress(OSError):
        print(line, flush=True)


def database() -> dict[str, str]:
    """Never on a command line, where every program of the Mac could read the password."""
    lines = SETTINGS.read_text().splitlines() if SETTINGS.exists() else []
    urls = [line.partition("=")[2].strip().strip("'\"") for line in lines if line.startswith("DATABASE_URL=")]
    if not urls or not urls[-1]:  # without an address, the tools would try a base of this Mac
        raise Stop(f"pas de DATABASE_URL dans {SETTINGS}")
    url = urlsplit(urls[-1])  # the pooler's session port: a copy keeps one connection from end to end
    here = url.hostname in ("127.0.0.1", "localhost")
    return {**os.environ, "PGHOST": url.hostname or "", "PGPORT": str(url.port or 5432).replace("6543", "5432"),
            "PGUSER": unquote(url.username or ""), "PGPASSWORD": unquote(url.password or ""),
            "PGDATABASE": url.path.lstrip("/"), "PGCONNECT_TIMEOUT": "20", "LC_ALL": "C",
            "PGSSLMODE": parse_qs(url.query).get("sslmode", ["prefer" if here else "require"])[0]}


def run(*command, **more) -> str:
    done = subprocess.run([str(part) for part in command], capture_output=True, text=True, **more)
    if done.returncode:
        said = (done.stderr.strip() or done.stdout.strip()).splitlines()[-3:]
        raise Stop(f"{Path(command[0]).name} : {' / '.join(said)}")
    return done.stdout


def ask(sql: str) -> list[list[str]]:
    said = run(PG / "psql", "-XqAt", "-F", "\t", "-v", "ON_ERROR_STOP=1", "-c", sql, env=database())
    return [line.split("\t") for line in said.splitlines()]


def read_again(copy: Path) -> tuple[dict[str, int], dict[str, str]]:
    """The whole copy, as a restore would read it: the rows of each table, and its columns."""
    rows, columns, table = {}, {}, None
    reading = subprocess.Popen([PG / "pg_restore", "--data-only", "-f", "-", copy],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    for line in reading.stdout:
        if table is None:
            if started := re.match(rb"COPY (\S+) \((.*)\) FROM stdin;$", line):
                table = started[1].decode()
                rows[table], columns[table] = 0, ",".join(sorted(started[2].decode().replace('"', "").split(", ")))
        elif line == b"\\.\n":
            table = None
        else:
            rows[table] += 1
    if reading.wait() or table:
        raise Stop(f"{copy.name} ne se relit pas jusqu'au bout : {reading.stderr.read().decode()[-200:].strip()}")
    return rows, columns


def holds(rows: dict[str, int]) -> str:
    return ", ".join(f"{rows.get(table, 0)} {name}" for table, name in SHOWN.items())


def copies() -> list[Path]:
    return sorted(COPIES.glob("clipfactory-*.dump"))


def backup(name: str = "clipfactory", least: dict[str, int] = MUST_HOLD) -> None:
    os.umask(0o077)
    COPIES.mkdir(parents=True, exist_ok=True)
    COPIES.chmod(0o700)
    unfinished = COPIES / "unfinished.part"  # never taken for a copy; the next one writes over it
    run(PG / "pg_dump", "-Fc", "-f", unfinished, *(f"--exclude-table-data={t}" for t in SESSIONS), env=database())
    unfinished.chmod(0o600)
    rows, _ = read_again(unfinished)
    if lacking := [t for t, wanted in least.items() if rows.get(t, -1) < wanted]:
        raise Stop(f"la copie s'ouvre, mais il y manque : {', '.join(lacking)}")
    copy = COPIES / f"{name}-{datetime.now():%Y%m%d-%H%M%S}.dump"
    unfinished.rename(copy)
    say(f"  {copy} : {copy.stat().st_size / 1024:.0f} Ko, relue en entier. {holds(rows)}")


def hours_old(copy: Path) -> float:
    return (time.time() - copy.stat().st_mtime) / 3600


def tonight() -> None:
    """The old ones go only after a good one was made: there is always one left."""
    backup()
    for copy in COPIES.glob("*.dump"):
        if hours_old(copy) > KEEP_DAYS * 24:
            copy.unlink()
            say(f"  {copy.name} : plus de {KEEP_DAYS} jours, effacée")


def last() -> None:
    if not (kept := copies()):
        raise Stop("AUCUNE COPIE DE LA BASE sur ce Mac. En faire une : la même commande, sans « last »")
    hours, held = hours_old(kept[-1]), holds(read_again(kept[-1])[0])
    say(f"  dernière copie de la base : il y a {hours:.0f} h, {held} ({len(kept)} gardées)")
    if hours > TOO_OLD_HOURS:
        raise Stop("LA COPIE DE LA NUIT N'A PAS EU LIEU. En faire une : la même commande, sans « last ». "
                   f"La raison : {LOG}")


# Every night.
def launchctl(*command) -> subprocess.CompletedProcess:
    return subprocess.run(["launchctl", *command], capture_output=True, text=True)


def domain(name: str = "") -> str:
    return f"gui/{os.getuid()}" + (f"/{name}" if name else "")


def running() -> list[str]:
    return [name for name in SERVICES if launchctl("print", domain(name)).returncode == 0]


def turn_off(names: list[str]) -> None:
    for name in names:
        launchctl("bootout", domain(name))  # it may answer "in progress": only the disappearance counts
        for _ in range(60):
            if name not in running():
                break
            time.sleep(0.5)
        else:
            raise Stop(f"{name} ne s'arrête pas, rien n'a été touché")
        say(f"  {name} : arrêté")


def turn_on(names: list[str]) -> None:
    for name in reversed(names):
        for _ in range(5):
            done = launchctl("bootstrap", domain(), str(AGENT.with_name(f"{name}.plist")))
            if name in running():
                break
            time.sleep(1)
        else:
            raise Stop(f"{name} NE REPART PAS : {done.stderr.strip()}. Le relancer avant tout le reste")
        say(f"  {name} : relancé")


def install() -> None:
    AGENT.parent.mkdir(parents=True, exist_ok=True)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    passed = {name: value for name, value in os.environ.items() if name.startswith("CF_")}
    AGENT.write_bytes(plistlib.dumps({
        "Label": LABEL, "ProgramArguments": [sys.executable, str(Path(__file__).resolve())],
        "StartCalendarInterval": {"Hour": 4, "Minute": 30}, "Nice": 10, "ProcessType": "Background",
        "StandardOutPath": str(LOG), "StandardErrorPath": str(LOG),
        **({"EnvironmentVariables": passed} if passed else {})}))
    before = copies()
    launchctl("bootout", domain(LABEL))
    if (done := launchctl("bootstrap", domain(), str(AGENT))).returncode:
        raise Stop(f"launchd n'en veut pas : {done.stderr.strip()}")
    launchctl("kickstart", domain(LABEL))
    say("  une copie chaque nuit à 4 h 30. La première, maintenant…")
    for _ in range(240):  # made by launchd, as it will be at night, not by this window
        if copies() != before:
            return last()
        time.sleep(0.5)
    raise Stop(f"rien au bout de deux minutes. La raison : {LOG}")


def remove() -> None:
    launchctl("bootout", domain(LABEL))
    AGENT.unlink(missing_ok=True)
    if launchctl("print", domain(LABEL)).returncode == 0:
        raise Stop("launchd la garde encore : recommencer")
    say(f"  plus de copie la nuit. Les {len(copies())} déjà faites restent dans {COPIES}")


# The way back.
# Whoever signed up after the copy keeps their account, and gets a trial again. The number of a customer at
# Stripe is kept as it is today: with it, what they bought since comes back the next time they use the site.
NEWER = """
insert into public.profiles ({columns}) select {columns} from pg_temp.today t
 where not exists (select 1 from public.profiles p where p.user_id = t.user_id)
   and exists (select 1 from auth.users u where u.id = t.user_id);
update public.profiles p set stripe_customer_id = t.stripe_customer_id from pg_temp.today t
 where t.user_id = p.user_id and p.stripe_customer_id is null and t.stripe_customer_id is not null;"""


def put_back(copy: Path, tables: list[str], columns: dict[str, str]) -> None:
    """In one transaction. An account that is still there is never written over: only the lost ones come back."""
    with tempfile.TemporaryDirectory(dir=COPIES) as folder:
        accounts, rest = Path(folder) / "accounts.sql", Path(folder) / "rest.sql"
        data = run(PG / "pg_restore", "--data-only", "-n", "auth", "-t", "users", "-t", "identities", "-f", "-", copy)
        script = ["create temp table today as table public.profiles; update pg_temp.today set trial_granted_at = null;",
                  "set session_replication_role = replica;"]  # no trigger: nobody of the copy gets a second trial
        for table in ACCOUNTS:
            # At the start of a line: a name somebody chose may hold the same words, never a real line break.
            block = data[data.index(f"\nCOPY {table} (") + 1:]
            block = block[: block.index("\n\\.\n") + 4]
            listed = block[block.index("("): block.index(") FROM stdin;") + 1]
            beside = "copy_" + table.partition(".")[2]
            script += [f"create temp table {beside} (like {table});",
                       block.replace(f"COPY {table} ", f"COPY pg_temp.{beside} ", 1),
                       f"insert into {table} {listed} select {listed[1:-1]} from pg_temp.{beside}"
                       " on conflict do nothing;"]
        script += [f"delete from {table};" for table in tables]
        accounts.write_text("\n".join(script) + "\n")
        run(PG / "pg_restore", "--data-only", "-n", "public", "-f", rest, copy)
        run(PG / "psql", "-Xq", "-v", "ON_ERROR_STOP=1", "--single-transaction", "-f", accounts, "-f", rest,
            "-c", NEWER.format(columns=columns["public.profiles"]), "-c", LINKS_HOLD, env=database())


def restore(name: str = "", write: str = "") -> None:
    copy = Path(name) if "/" in name else COPIES / name
    if not name or not copy.is_file():
        raise Stop("dire laquelle : " + (", ".join(c.name for c in copies()[-5:]) or "il n'y en a aucune"))
    rows, columns = read_again(copy)
    now = dict(ask(COLUMNS))
    tables = [t for t in columns if t.startswith("public.")]
    if other := [t for t in (*ACCOUNTS, *tables) if columns.get(t) != now.get(t)]:
        raise Stop(f"cette copie vient d'une autre version de la base ({', '.join(other)}). "
                   "La remettre là compterait des minutes comme des clips : ne pas insister")
    here = {t: int(ask(f"select count(*) from {t}")[0][0]) for t in (*ACCOUNTS, *tables)}
    for table in (*ACCOUNTS, *tables):
        say(f"  {table:28} {here[table]:>7} aujourd'hui, {rows[table]:>7} dans la copie")
    if alone := sorted(t for t in now if t.startswith("public.") and t not in tables):
        say(f"  pas dans la copie, laissées comme elles sont : {', '.join(alone)}")
    if write != "--write":
        say("  rien n'a été touché. Pour la remettre : la même commande, avec --write")
        return
    were_on = running()
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    try:
        turn_off(were_on)
        say("  une copie de ce qu'il y a maintenant, même abîmé :")
        backup("before-restore", {})  # under another name: never the last good one
        put_back(copy, tables, columns)
    finally:
        turn_on(were_on)
    say("  remise. Ce qui s'est passé depuis cette copie n'y est pas : la fiche dit comment le retrouver")


COMMANDS = {"": tonight, "last": last, "install": install, "remove": remove, "restore": restore}

if __name__ == "__main__":
    name, *words = [*sys.argv[1:], ""][: max(1, len(sys.argv) - 1)]
    say(f"{datetime.now():%d/%m/%Y %H:%M:%S} {name or 'backup'}")
    try:
        if name not in COMMANDS:
            raise Stop(f"commandes : (rien), {', '.join(list(COMMANDS)[1:])}")
        COMMANDS[name](*words)
    except (Stop, OSError, subprocess.SubprocessError) as reason:
        sys.exit(f"STOP {name or 'backup'} : {reason}")
    say(f"OK {name or 'backup'}")

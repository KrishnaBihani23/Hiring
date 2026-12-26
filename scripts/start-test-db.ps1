# Starts the throwaway Supabase stack that automated tests use (ports 544xx),
# applies every migration to it, and marks it as the test database.
#
# It is a different project from the dev stack on 54321: its own database,
# storage and auth users. Nothing here touches the dev stack or any cloud
# project. Safe to run again; use -Reset to wipe the test data.
param([switch]$Reset)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$workdir = Join-Path $root "testdb"
$cli = "supabase@3.8.0"

if (-not (docker info 2>$null)) {
    Write-Host "Docker is not running. Start Docker Desktop and try again." -ForegroundColor Yellow
    exit 1
}

# The migrations live in supabase/migrations; the test project gets a copy so
# the CLI applies exactly the same schema.
$target = Join-Path $workdir "supabase\migrations"
if (Test-Path $target) { Remove-Item $target -Recurse -Force }
New-Item -ItemType Directory -Force $target | Out-Null
Copy-Item (Join-Path $root "supabase\migrations\*.sql") $target

Write-Host "Starting the test Supabase stack (project hiring-test, API 54421)..."
# The CLI prints the stack's keys when it finishes; that line is filtered out
# so keys never reach the terminal or a log. Read them with:
#   npx supabase@3.8.0 status --workdir testdb
npx $cli start --workdir $workdir --exclude studio,realtime,imgproxy,inbucket,local_smtp,mailpit,logflare,vector,supavisor,edge-runtime |
    Where-Object { $_ -notmatch '"(ANON_KEY|SERVICE_ROLE_KEY|JWT_SECRET|PUBLISHABLE_KEY|SECRET_KEY|S3_PROTOCOL)' }
if ($LASTEXITCODE -ne 0) {
    Write-Host "The test stack did not start. Nothing else was run." -ForegroundColor Red
    exit $LASTEXITCODE
}

if ($Reset) {
    Write-Host "Resetting the TEST database (dev data is not touched)..."
    npx $cli db reset --workdir $workdir
} else {
    npx $cli migration up --workdir $workdir
}
if ($LASTEXITCODE -ne 0) {
    Write-Host "Migrations failed on the test stack." -ForegroundColor Red
    exit $LASTEXITCODE
}

# The marker the test suite checks before it will run. Without it the suite
# refuses to start, so tests can never run against dev or cloud data.
$sql = @"
create table if not exists public.test_database_marker (
    id boolean primary key default true,
    note text not null,
    constraint test_database_marker_single check (id)
);
insert into public.test_database_marker (id, note)
values (true, 'hiring-test: throwaway database for automated tests')
on conflict (id) do nothing;
grant select on public.test_database_marker to service_role;
"@
$sql | docker exec -i supabase_db_hiring-test psql -U postgres -d postgres -v ON_ERROR_STOP=1 -q
if ($LASTEXITCODE -ne 0) {
    Write-Host "The test database marker could not be written." -ForegroundColor Red
    exit $LASTEXITCODE
}

Write-Host ""
Write-Host "Test stack ready on http://127.0.0.1:54421 (database 54422)." -ForegroundColor Green
Write-Host "Run the tests with:  cd backend; .venv\Scripts\python.exe -m pytest tests/ -q"

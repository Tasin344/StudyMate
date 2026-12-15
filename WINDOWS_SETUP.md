# StudyMate on Windows — Quick Start

## One-command launch
```powershell
# PowerShell (recommended - handles installs automatically)
.\start_studymate.ps1

# Or CMD batch version
.\start_studymate.bat
```

That's it. The script will:
1. **Install Python 3.12+** (via winget/chocolatey/scoop) if missing
2. **Install MariaDB** (via winget/chocolatey/scoop) if missing, create `studymate` database + user
3. **Install Redis** (via winget/chocolatey/scoop) if missing
4. **Create virtual environment** and install all Python dependencies
5. **Run Django migrations** on the `studymate` database
6. **Create admin user** (`admin` / `Sm-Hyb2eqog6ggF5koo`)
7. **Start Django server** on http://127.0.0.1:8000/

## Options
```powershell
# Skip MariaDB install (use existing)
.\start_studymate.ps1 -NoMariaDB

# Skip Redis install (use existing)
.\start_studymate.ps1 -NoRedis

# Also start e2e test server on :8020
.\start_studymate.ps1 -E2E

# Batch version
.\start_studymate.bat --no-mariadb --e2e
```

## What gets installed/configured

| Component | Default | Notes |
|-----------|---------|-------|
| Python | 3.12+ | Via winget/choco/scoop |
| MariaDB | 11.x | Service `MariaDB`, port 3306 |
| Redis | 7.x | Service `Redis`, port 6379 |
| Database | `studymate` | User `studymate` / pass `studymate_pass` |
| Django | Dev server | http://127.0.0.1:8000/ |
| Admin | `admin` | Pass `Sm-Hyb2eqog6ggF5koo` |

## Database access
- **MariaDB CLI:** `mysql -u studymate -p studymate` (password: `studymate_pass`)
- **phpMyAdmin:** Install separately (`winget install phpmyadmin.phpmyadmin`) or use MariaDB CLI
- **Connection:** `host=127.0.0.1 port=3306 db=studymate user=studymate password=studymate_pass`

## Logs
```
%LOCALAPPDATA%\StudyMate\logs\
  runserver.log    - Django server output
  e2e8020.log      - E2E server (if --e2e)
```

## Troubleshooting

**"Python not found"**
```powershell
winget install Python.Python.3.12
# Restart terminal, re-run
```

**"MariaDB service not found"**
```powershell
winget install MariaDB.Server
# Service name is "MariaDB"
```

**"Redis service not found"**
```powershell
winget install Redis.Redis
# Service name is "Redis"
```

**"Access denied for user"**
- The script creates user `studymate` with password `studymate_pass`
- If you changed it, update `.env` or environment variables

**Port already in use**
```powershell
# Check what's on the port
netstat -ano | findstr :8000
# Kill the process
taskkill /PID <pid> /F
```

**AppArmor / permission errors (WSL)**
- Not applicable on native Windows
- If using WSL2, use the Linux `studymate-up` script instead

## Manual steps (if script fails)

1. **Install prerequisites:**
   ```powershell
   winget install Python.Python.3.12 MariaDB.Server Redis.Redis
   ```

2. **Create database:**
   ```cmd
   mysql -u root -e "CREATE DATABASE studymate CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci; CREATE USER 'studymate'@'localhost' IDENTIFIED BY 'studymate_pass'; GRANT ALL ON studymate.* TO 'studymate'@'localhost'; FLUSH PRIVILEGES;"
   ```

3. **Setup project:**
   ```cmd
   cd C:\StudyMate
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   set DB_HOST=127.0.0.1& set DB_PORT=3306& set DB_NAME=studymate& set DB_USER=studymate& set DB_PASSWORD=studymate_pass& set DJANGO_SETTINGS_MODULE=studymate.settings& set AI_PROVIDER=local
   python manage.py migrate
   python manage.py shell -c "from django.contrib.auth import get_user_model; User=get_user_model(); User.objects.filter(username='admin').exists() or User.objects.create_superuser('admin', 'admin@local', 'Sm-Hyb2eqog6ggF5koo')"
   python manage.py runserver
   ```

## After reboot
Just run `.\start_studymate.ps1` again — it detects what's already running and only starts what's missing.

## Production deployment
For production on Windows, use:
- **IIS + wfastcgi** or **Docker** (recommended)
- **PostgreSQL** instead of MariaDB (if preferred)
- **Environment variables** for secrets (not `.env`)
- **HTTPS** with a real certificate
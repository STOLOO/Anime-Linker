module.exports = {
  apps: [{
    name: "anilink",
    script: "venv/bin/python",     // ← ПУТЬ К PYTHON ИЗ VENV
    args: "main.py",
    cwd: "/root/Anilink",
    interpreter: "none",           // ← НЕ использовать другой интерпретатор
    env: {
      PYTHONUNBUFFERED: "1"
    },
    error_file: "/root/Anilink/pm2_error.log",
    out_file: "/root/Anilink/pm2_out.log",
    log_file: "/root/Anilink/pm2_combined.log",
    time: true,
    autorestart: true,
    watch: false,
    max_memory_restart: "500M",
    restart_delay: 3000
  }]
};

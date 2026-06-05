// PM2 process map for keyword-pipeline on spark.
// 3 procs: pg tunnel (spark->54 Postgres), api (uvicorn), reverse tunnel (spark->54 public).
module.exports = {
  apps: [
    {
      name: 'kw-pg-tunnel',
      script: 'ssh',
      args: '-NT -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -o ServerAliveCountMax=3 -L 55433:127.0.0.1:5432 root@54.39.104.126',
      autorestart: true,
      restart_delay: 5000,
      max_restarts: 100000,
    },
    {
      name: 'kw-api',
      cwd: '/home/mikeeshattuk/keyword-pipeline',
      script: './start.sh',
      autorestart: true,
      restart_delay: 3000,
      max_restarts: 100000,
    },
    {
      name: 'kw-reverse-tunnel',
      script: 'ssh',
      args: '-NT -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -o ServerAliveCountMax=3 -R 14010:127.0.0.1:4010 root@54.39.104.126',
      autorestart: true,
      restart_delay: 5000,
      max_restarts: 100000,
    },
  ],
};

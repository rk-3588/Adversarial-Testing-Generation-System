# 单用户服务器部署

控制台默认只监听 `127.0.0.1:8000`，建议放在服务器的 Caddy、Nginx 或现有 HTTPS 反向代理后面。它会读取项目中的 `runs/`、`candidates/`、`rejects/`、`problems/` 和 `ideas/`，运行产物通过 volume 持久化。

## Docker Compose

在项目目录创建一个只用于部署的 `.env`（不要提交）：

```dotenv
LAB_USERNAME=teacher
LAB_PASSWORD=use-a-long-random-password
```

确认 `.env.generator` 与 `.env.solvers` 已存在后执行：

```bash
docker compose up -d --build
docker compose logs -f lab-console
```

将反向代理指向 `http://127.0.0.1:8000`。FastAPI 内置 Basic Auth 作为最后一道保护；公网部署仍应使用 HTTPS。`/api/health` 不要求认证，便于服务监控。

## 重要限制

容器会安装 PowerShell 和 Promptfoo，以兼容现有 `run_full_loop.py` 的评测入口。模型生成代码仍会在该容器中执行；公网长期运行时应把它部署在专用服务器，不要与敏感业务共用宿主机。单用户场景暂不引入账户表、角色权限和分布式队列。

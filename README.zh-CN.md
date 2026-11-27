# AI Weekly Digest（中文说明）

每周一封邮件，告诉你 **AI/ML 业界正在认真讨论的方法、模型、论文、工具和课程**，让你不会是最后一个知道的人。程序跑在 GitHub Actions 上，免费；你只需要提供 Anthropic API key 和一个发信邮箱。

```
📌 本周一句话
🔥 必看       0–3 条
📋 值得知道   0–5 条
🔧 框架更新（vLLM、Transformers、PyTorch）：每个 2–3 个要点
```

每周最多 10 条，**可以是 0 条**。平淡的一周就只发一封很短的邮件。

## 怎么筛选

1. **读约 17 个可靠来源**：前沿实验室（Anthropic、OpenAI、DeepMind）、工程博客（Google Research、Meta、Netflix、Pinterest、Stripe 等）、newsletter（Latent Space、Import AI、Simon Willison、Interconnects），以及框架的 release notes。
2. **抽取每篇文章具体讨论的东西**：论文、模型、方法、工具、课程。论文和课程没有专门的来源，只有被这些来源讨论时才会进入候选。
3. **合并同一事物的不同提及**，跨来源，也跨周。
4. **打分**：跨来源信号（被几类不同来源讨论，旧的提及会衰减）、模型判断的重要性，再加上你的兴趣带来的小幅加成。
5. **查证**：每一条都要在一手页面上核实（arXiv、官方博客或课程页、GitHub），核实不了的直接丢掉。
6. 由更强的模型按**绝对门槛**筛选并写总结。推荐过的内容不会再推荐。

每期周报都会 commit 到 `digests/`，附带所有被筛掉的候选和分数，方便看清楚每条为什么入选或落选。

## 快速上手（大约 10 分钟）

1. **创建你自己的仓库**：点 **Use this template → Create a new repository**。
2. **编辑 `config/profile.yaml`**：描述你自己、你的兴趣（只是软偏好），以及输出语言（`zh` 表示中文正文、技术术语保留英文）。可以直接参考 `examples/profiles/mle-recsys-agentic.zh.yaml`。
3. **编辑 `config/delivery.yaml`**：时区、星期几、几点。然后运行下面的命令，用输出替换 `.github/workflows/weekly.yml` 里的两行 `cron:`：
   ```bash
   pip install . && python -m digest cron
   ```
   默认就是美西时间每周五 18:45，用这个时间的话不需要改。
4. **添加 Secrets**：仓库 **Settings → Secrets and variables → Actions → New repository secret**：

   | Secret | 填什么 |
   |---|---|
   | `ANTHROPIC_API_KEY` | 在 [console.anthropic.com](https://console.anthropic.com) 申请，按用量付费，和 Claude 订阅分开计费 |
   | `SMTP_USER` | 用来发信的 Gmail 地址 |
   | `SMTP_PASSWORD` | Gmail 的**应用专用密码**（App Password），不是登录密码 |
   | `EMAIL_TO` | 收件地址，比如你的 Hotmail；多个地址用逗号分隔 |

   **生成 Gmail 应用专用密码**：先给这个 Google 账号开启两步验证，然后打开 [myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords)，新建一个应用密码，把生成的 16 位密码（去掉空格）填进 `SMTP_PASSWORD`。

5. **测试**：打开 **Actions → Weekly digest → Run workflow**，选择：
   - `check-sources`：检查每个来源是否能正常访问
   - `dry-run`：生成周报但不发送；在运行页面下载 `digest-preview` 文件查看效果
   - `run`：真正生成并发送，同时 commit 周报和状态

之后它会每周自动运行。**第一封邮件可能进 Hotmail 的垃圾箱**，标记为"不是垃圾邮件"，或者把发件的 Gmail 加入安全发件人即可。

## 配置文件

| 文件 | 内容 |
|---|---|
| `config/profile.yaml` | 你是谁、兴趣（软偏好）、输出语言 |
| `config/sources.yaml` | 信息源，每个都可以关闭；`check-sources` 用来检查 |
| `config/scoring.yaml` | 权重、门槛、条数上限、使用的模型 |
| `config/delivery.yaml` | 发送方式 `smtp` / `resend` / `none`、时区、星期、时间 |

## 注意

* **费用**：抽取和打分用便宜的模型，只有排名前约 20 的候选才交给更强的模型。每次运行的 token 用量会记录在日志和周报存档里。
* **历史积累**：跨周累积需要几周的数据，前几期效果会弱一些。
* **GitHub 定时任务**可能会延迟启动。程序会接受配置时间之后 `window_hours` 小时内的运行，同一天不会重复发送。
* 不覆盖 X/Twitter（没有免费 API），通过 newsletter 间接覆盖。

# Chatroom Client for LunaBot

### Usage

1. Install dependencies (Python 3.8+ required):

```bash
pip install -r requirements.txt
```

2. Configure the service by editing the `config.yaml`.

   `server.host` 支持两种写法：

   - 纯主机名/IP + `server.port`，如 `host: '1.2.3.4'`、`port: 24444`，客户端连接 `ws://1.2.3.4:24444`
   - 完整链接（可不带端口），如 `host: 'wss://example.com/chatroom'`，此时 `port` 可省略；
     不带协议头且未填 `port` 时（如 `host: 'example.com/chatroom'`）默认走 `wss`(443)，适用于 nginx 反代接入

3. Update the configuration of LunaBot by modifying `config/chatroom.yaml`.

4. Run the client:

```bash
python client.py
```


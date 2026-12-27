# HTTPS tunnel for the local MCP server

Voice Agent Builder calls remote HTTPS MCP. The solver stays on this Mac. `./scripts/dev_http_local.sh` listens on `127.0.0.1:8000`. `./scripts/tunnel.sh` publishes that port with ngrok. It does not start the listener, print `VCFD_AUTH_TOKEN`, or launch EC2.

On this Mac, the preferred launch after the FastMCP server is running is `./scripts/start-ngrok.sh`. That script runs `ngrok http --url=stubble-snowshoe-aloft.ngrok-free.dev 8000` in the foreground. `./scripts/tunnel.sh` remains available for start, status, and stop.

## Bearer token

Export a long random `VCFD_AUTH_TOKEN` in the shell that runs the listener, and export the same value in the shell that runs the tunnel. Do not commit it and do not write it into the repo.

`./scripts/tunnel.sh start` refuses to run when that variable is empty. It does not read `.env` and it does not print the token. An empty token is localhost-only. Do not tunnel a listener that was started without `VCFD_AUTH_TOKEN`.

In Voice Agent Builder set:

- Server URL: `https://<tunnel-host>/mcp`
- Server label: `vcfd`
- Authorization: `Bearer <VCFD_AUTH_TOKEN>`

## Start and stop

```bash
export VCFD_AUTH_TOKEN='(long random value; do not commit)'
./scripts/dev_http_local.sh
```

In another shell, with the same token exported:

```bash
./scripts/tunnel.sh start
./scripts/tunnel.sh status
./scripts/tunnel.sh stop
```

`start` prints the public https URL and the connector URL with `/mcp`. If that host is not the one already saved on the xAI connector, update the connector.

## Reserved domain

Set a stable URL when you have one:

```bash
export NGROK_URL='https://your-name.ngrok.app'
./scripts/tunnel.sh start
```

The helper runs `ngrok http 8000 --url "$NGROK_URL"`. Use your own hostname the same way (`https://mcp.example.com`).

## Free tier

A tunnel that is not pinned to your account's dev domain or to a reserved domain gets a new URL each time ngrok restarts. The free plan also assigns one dev domain that you do not name, and `ngrok http 8000` may reuse it. After every start, compare the printed host with the xAI connector and update Server URL when they differ.

A name you choose is the paid path. The Hobbyist plan reserves an ngrok hostname such as `your-name.ngrok.app`. Pay-as-you-go can use your own domain. Domain rules: [ngrok domains](https://ngrok.com/docs/gateway/domains).

## Shut the tunnel down

`delete_case` and `stop_job` are on the public MCP endpoint. `delete_case` and `clean_case` still need `confirm=true`. Stop ngrok when you are not actively testing:

```bash
./scripts/tunnel.sh stop
```

Stopping the tunnel leaves the local listener running. Stop that process in its own terminal when you are finished with it.

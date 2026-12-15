# Records the README demo GIFs (light and dark page) with the CLI from this checkout:
#   docker build -f assets/Dockerfile.vhs -t pyarch-vhs .
#   docker run --rm -v "$PWD:/vhs" pyarch-vhs assets/pyarch-demo-light.tape
#   docker run --rm -v "$PWD:/vhs" pyarch-vhs assets/pyarch-demo-dark.tape
FROM ghcr.io/charmbracelet/vhs:latest

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /usr/local/bin/
ENV UV_TOOL_BIN_DIR=/usr/local/bin UV_LINK_MODE=copy
COPY pyproject.toml README.md LICENSE /pyarch/
COPY src /pyarch/src
RUN uv tool install /pyarch

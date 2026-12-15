FROM nginx:1.31-alpine3.24-slim
RUN apk upgrade --no-cache
RUN sed -i 's|^[[:space:]]*pid[[:space:]].*;[[:space:]]*$|pid /tmp/nginx.pid;|' /etc/nginx/nginx.conf \
    && grep -q '^pid /tmp/nginx.pid;$' /etc/nginx/nginx.conf
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY index.html /usr/share/nginx/html/index.html
COPY 50x.html /usr/share/nginx/html/50x.html
COPY favicon.svg /usr/share/nginx/html/favicon.svg
COPY i18n.js /usr/share/nginx/html/i18n.js
COPY app.js /usr/share/nginx/html/app.js
COPY legacy-history.js /usr/share/nginx/html/legacy-history.js
COPY legacy-memory.js /usr/share/nginx/html/legacy-memory.js
COPY tools.js /usr/share/nginx/html/tools.js
COPY cloud.js /usr/share/nginx/html/cloud.js
COPY alerts.js /usr/share/nginx/html/alerts.js
COPY styles.css /usr/share/nginx/html/styles.css
COPY pe-lab.html /usr/share/nginx/html/pe-lab.html
COPY pe-lab.js /usr/share/nginx/html/pe-lab.js
COPY pe-lab.css /usr/share/nginx/html/pe-lab.css
COPY engineering-hub.html /usr/share/nginx/html/engineering-hub.html
COPY engineering-hub.js /usr/share/nginx/html/engineering-hub.js
COPY portal.html /usr/share/nginx/html/portal.html
COPY portal.js /usr/share/nginx/html/portal.js

# hadolint ignore=DL3066
USER nginx
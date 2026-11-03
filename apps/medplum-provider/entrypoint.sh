#!/bin/sh

envsubst < /usr/share/nginx/html/config.template.js > /usr/share/nginx/html/config.js
envsubst '${AGENT_BACKEND_API_KEY}' < /etc/nginx/conf.d/default.conf.template > /etc/nginx/conf.d/default.conf

exec nginx -g "daemon off;"

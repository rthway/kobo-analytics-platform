FROM postgres:16-alpine
RUN apk add --no-cache openssl && install -d -o postgres -g postgres /backups
COPY backup.sh restore.sh loop.sh /usr/local/bin/
RUN chmod +x /usr/local/bin/backup.sh /usr/local/bin/restore.sh /usr/local/bin/loop.sh
USER postgres
ENTRYPOINT []
CMD ["loop.sh"]

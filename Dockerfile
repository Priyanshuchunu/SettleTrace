FROM python:3.12-slim
WORKDIR /app
RUN groupadd --system settle && useradd --system --gid settle settle && mkdir /app/data && chown settle:settle /app/data
COPY --chown=settle:settle app.py settle.py intelligence.py security.py reports.py index.html style.css dashboard.js ./
COPY --chown=settle:settle examples ./examples/
USER settle
EXPOSE 8086
VOLUME ["/app/data"]
CMD ["python","app.py","--host","0.0.0.0"]

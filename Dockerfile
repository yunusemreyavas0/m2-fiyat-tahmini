FROM python:3.12-slim
WORKDIR /app
COPY server.py index.html ./
ENV PORT=10000
EXPOSE 10000
CMD ["python", "server.py"]

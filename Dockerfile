FROM python:3.12-slim
WORKDIR /app
COPY . .
RUN pip install --no-cache-dir ".[all]"
EXPOSE 5020/tcp 47808/udp
ENTRYPOINT ["ahu-sim"]
CMD ["run", "--speed", "60"]

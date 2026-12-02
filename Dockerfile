FROM scratch
COPY build/canarylab /canarylab
USER 10001:10001
EXPOSE 8080
ENTRYPOINT ["/canarylab"]

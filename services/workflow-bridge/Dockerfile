# NexusAI workflow bridge: Spring Boot + Flowable (BPM-001). Built with Maven in the image; runs as non-root on a
# JRE with a read-only root filesystem in Compose.
FROM maven:3.10.2-eclipse-temurin-21-noble AS build
WORKDIR /build
COPY pom.xml .
RUN --mount=type=cache,target=/root/.m2 mvn -q -B dependency:go-offline
COPY src src
RUN --mount=type=cache,target=/root/.m2 mvn -q -B -DskipTests package

FROM eclipse-temurin:21-jre-noble AS runtime
LABEL org.opencontainers.image.title="nexus-workflow-bridge" \
      org.opencontainers.image.description="NexusAI workflow bridge: Flowable BPMN engine behind a service-token API" \
      org.opencontainers.image.licenses="Apache-2.0"
# Apply Ubuntu security updates published after the base image was built.
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/*
RUN groupadd --system --gid 10001 nexus && useradd --system --uid 10001 --gid nexus --home /app nexus
WORKDIR /app
COPY --from=build /build/target/workflow-bridge.jar /app/workflow-bridge.jar
USER 10001
EXPOSE 8080
ENV JAVA_TOOL_OPTIONS="-XX:MaxRAMPercentage=70 -XX:+ExitOnOutOfMemoryError -Djava.io.tmpdir=/tmp"
HEALTHCHECK --interval=10s --timeout=5s --retries=30 \
  CMD ["bash", "-c", "exec 3<>/dev/tcp/127.0.0.1/8080 && printf 'GET /actuator/health/readiness HTTP/1.0\\r\\n\\r\\n' >&3 && grep -q '\"UP\"' <&3"]
ENTRYPOINT ["java", "-jar", "/app/workflow-bridge.jar"]

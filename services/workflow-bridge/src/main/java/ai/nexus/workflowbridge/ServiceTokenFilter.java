package ai.nexus.workflowbridge;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Map;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

/**
 * Service-to-service authentication: every Flowable API call needs {@code Authorization: Bearer <token>} with one
 * of the configured service tokens. The control plane deploys and starts processes; the workflow worker uses the
 * external worker API. Only the liveness and readiness probes are open. Tokens are compared in constant time.
 */
@Component
@Order(Ordered.HIGHEST_PRECEDENCE)
public class ServiceTokenFilter extends OncePerRequestFilter {

    private final Map<String, byte[]> tokens;

    public ServiceTokenFilter(
            @Value("${nexus.bridge.control-plane-token}") String controlPlaneToken,
            @Value("${nexus.bridge.worker-token}") String workerToken) {
        if (controlPlaneToken.length() < 32 || workerToken.length() < 32) {
            throw new IllegalStateException("Service tokens must have at least 32 characters.");
        }
        this.tokens = Map.of(
                "control-plane", controlPlaneToken.getBytes(StandardCharsets.UTF_8),
                "workflow-worker", workerToken.getBytes(StandardCharsets.UTF_8));
    }

    @Override
    protected boolean shouldNotFilter(HttpServletRequest request) {
        String path = request.getRequestURI();
        return path.equals("/actuator/health") || path.startsWith("/actuator/health/");
    }

    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response, FilterChain chain)
            throws ServletException, IOException {
        String header = request.getHeader("Authorization");
        if (header != null && header.startsWith("Bearer ")) {
            byte[] presented = header.substring(7).trim().getBytes(StandardCharsets.UTF_8);
            for (byte[] token : tokens.values()) {
                if (MessageDigest.isEqual(presented, token)) {
                    chain.doFilter(request, response);
                    return;
                }
            }
        }
        response.setStatus(HttpServletResponse.SC_UNAUTHORIZED);
        response.setContentType("application/problem+json");
        response.getWriter().write(
                "{\"type\":\"about:blank\",\"title\":\"Unauthorized\",\"status\":401,"
                        + "\"code\":\"authentication_failed\",\"detail\":\"A valid service token is required.\"}");
    }
}

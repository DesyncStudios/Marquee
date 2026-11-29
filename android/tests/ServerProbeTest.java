package app.marquee;

import com.sun.net.httpserver.HttpServer;

import java.io.IOException;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.nio.charset.StandardCharsets;

/**
 * Connect's "that's your Jellyfin, not Marquee" check (ServerProbe), against fake servers
 * on this machine. Plain Java: run by tests\run-tests.ps1 (and by build.ps1 before a build).
 */
public final class ServerProbeTest {
    private static int failures = 0;

    public static void main(String[] args) throws Exception {
        HttpServer jellyfin = fake("{\"LocalAddress\":\"http://10.0.0.5:8096\",\"ServerName\":\"Test\",\"Version\":\"10.11.2\","
                + "\"ProductName\":\"Jellyfin Server\",\"OperatingSystem\":\"\",\"Id\":\"abc123\",\"StartupWizardCompleted\":true}");
        HttpServer noProduct = fake("{\"ServerName\":\"Test\",\"Version\":\"4.8.0\",\"Id\":\"def456\"}");
        HttpServer website = website();
        try {
            String j = "http://127.0.0.1:" + jellyfin.getAddress().getPort();
            check("Jellyfin at the address", true, ServerProbe.jellyfinAt(j, "test"));
            check("Jellyfin with a trailing slash", true, ServerProbe.jellyfinAt(j + "/", "test"));
            check("Jellyfin with a path typed (/stats): asks the origin too", true, ServerProbe.jellyfinAt(j + "/stats", "test"));
            check("a server that doesn't say it's Jellyfin", false,
                    ServerProbe.jellyfinAt("http://127.0.0.1:" + noProduct.getAddress().getPort(), "test"));
            check("a website that answers every path", false,
                    ServerProbe.jellyfinAt("http://127.0.0.1:" + website.getAddress().getPort() + "/stats", "test"));
            check("nothing listening", false, ServerProbe.jellyfinAt("http://127.0.0.1:" + freePort(), "test"));

            check("Jellyfin's answer", true, ServerProbe.isJellyfin("{\"ProductName\":\"Jellyfin Server\",\"Id\":\"x\"}"));
            check("any other ProductName", false, ServerProbe.isJellyfin("{\"ProductName\":\"Another Server\",\"Id\":\"x\"}"));
            check("a Marquee healthz", false, ServerProbe.isJellyfin("{\"ok\":true,\"bot_ready\":true}"));

            check("the message names Jellyfin", true, ServerProbe.NOT_MARQUEE.startsWith("That's your Jellyfin server, not Marquee."));
            check("the message says where Marquee's address is", true,
                    ServerProbe.NOT_MARQUEE.contains("Settings → Remote access") && ServerProbe.NOT_MARQUEE.contains(":8099"));

            check("origin of an address with a path", "https://example.org", ServerProbe.origin("https://example.org/stats"));
            check("origin of a bare address", null, ServerProbe.origin("http://127.0.0.1:8096"));
        } finally {
            jellyfin.stop(0);
            noProduct.stop(0);
            website.stop(0);
        }
        if (failures > 0) {
            System.out.println(failures + " ServerProbe test(s) failed");
            System.exit(1);
        }
        System.out.println("ServerProbe: all tests passed");
    }

    /** A fake server: /System/Info/Public answers with this JSON, everything else is 404. */
    private static HttpServer fake(String publicInfo) throws IOException {
        HttpServer s = HttpServer.create(new InetSocketAddress(InetAddress.getLoopbackAddress(), 0), 0);
        s.createContext("/", ex -> {
            boolean info = ex.getRequestURI().getPath().equals("/System/Info/Public");
            byte[] body = (info ? publicInfo : "{\"detail\":\"Not Found\"}").getBytes(StandardCharsets.UTF_8);
            ex.getResponseHeaders().set("Content-Type", "application/json");
            ex.sendResponseHeaders(info ? 200 : 404, body.length);
            try (OutputStream o = ex.getResponseBody()) {
                o.write(body);
            }
        });
        s.start();
        return s;
    }

    /** A plain website: 200 and the same HTML page for every path. */
    private static HttpServer website() throws IOException {
        HttpServer s = HttpServer.create(new InetSocketAddress(InetAddress.getLoopbackAddress(), 0), 0);
        s.createContext("/", ex -> {
            byte[] body = "<!doctype html><title>Home</title><p>Hello</p>".getBytes(StandardCharsets.UTF_8);
            ex.getResponseHeaders().set("Content-Type", "text/html");
            ex.sendResponseHeaders(200, body.length);
            try (OutputStream o = ex.getResponseBody()) {
                o.write(body);
            }
        });
        s.start();
        return s;
    }

    private static int freePort() throws IOException {
        try (ServerSocket s = new ServerSocket(0, 1, InetAddress.getLoopbackAddress())) {
            return s.getLocalPort();
        }
    }

    private static void check(String what, Object want, Object got) {
        boolean ok = want == null ? got == null : want.equals(got);
        System.out.println((ok ? "  ok    " : "  FAIL  ") + what + (ok ? "" : " (wanted " + want + ", got " + got + ")"));
        if (!ok) {
            failures++;
        }
    }
}

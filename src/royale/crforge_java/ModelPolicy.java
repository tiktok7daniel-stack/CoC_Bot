/*
 * Part of Clash Farmer. It stands in for crforge's class of the same name (Apache-2.0,
 * https://github.com/voonhous/crforge) when crforge's own visualizer shows a battle played by
 * Clash Farmer's models: instead of running an ONNX file it asks the process that runs the models.
 * SPDX-License-Identifier: Apache-2.0
 */

package org.crforge.desktop.model;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.DataInputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.Socket;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.crforge.env.EnvConfig;
import org.crforge.env.LiveBattle;
import org.crforge.env.Schema;
import org.crforge.env.Vocabulary;

public final class ModelPolicy implements AutoCloseable {

  public static final float CLOSED = -1e8f;

  public record Decision(float[] first, float[][] tiles, float value, float winLogit, int action) {}

  public enum TemperatureMode {
    ALL,
    INNER
  }

  private final JsonNode settings;
  private final Socket socket;
  private final OutputStream out;
  private final DataInputStream in;

  /** Asks the models away from the window's thread, so the window never waits for them. */
  private final ExecutorService asking =
      Executors.newSingleThreadExecutor(
          run -> {
            Thread thread = new Thread(run, "models");
            thread.setDaemon(true);
            return thread;
          });

  private CompletableFuture<int[]> answer;

  private ModelPolicy(JsonNode settings) throws IOException {
    this.settings = settings;
    socket = new Socket(InetAddress.getLoopbackAddress(), settings.get("port").asInt());
    socket.setTcpNoDelay(true);
    out = socket.getOutputStream();
    in = new DataInputStream(socket.getInputStream());
    out.write(settings.get("token").asText().getBytes("US-ASCII"));
    out.flush();
  }

  /** The file names the port of the process that runs the models. */
  public static ModelPolicy load(Path file) throws IOException {
    return new ModelPolicy(new ObjectMapper().readTree(Files.readAllBytes(file)));
  }

  public String source() {
    return "Clash Farmer";
  }

  public String property(String key) {
    JsonNode value = settings.get(key);
    return value == null ? null : value.asText();
  }

  public boolean readsOtherSide() {
    return false;
  }

  public boolean givesWinLogit() {
    return false;
  }

  public String dataVersion() {
    return settings.path("data_version").asText();
  }

  /** Whether both sides are played from the screen. */
  boolean byHand() {
    return settings.path("by_hand").asBoolean();
  }

  /** Whether both sides are the models'. */
  boolean both() {
    return settings.path("both").asBoolean();
  }

  /** The tower troop of a side. */
  String towers(int side) {
    return settings.get("towers").get(side).asText();
  }

  /** The battle to show now, as the process that trains names it; null when the arguments name it. */
  JsonNode battle() {
    if (!settings.path("follow").asBoolean()) {
      return null;
    }
    answer = null;
    try {
      return CompletableFuture.supplyAsync(
              () -> {
                write(new byte[] {'B'});
                try {
                  byte[] text = new byte[in.readInt()];
                  in.readFully(text);
                  return new ObjectMapper().readTree(text);
                } catch (IOException e) {
                  throw new IllegalStateException("the training is over", e);
                }
              },
              asking)
          .get();
    } catch (InterruptedException | ExecutionException e) {
      throw new IllegalArgumentException("the training is over", e);
    }
  }

  public EnvConfig config(int level, int towerLevel) {
    return EnvConfig.DEFAULT;
  }

  public void check(Vocabulary vocabulary, EnvConfig config) {
    JsonNode names = settings.get("sizes");
    if (names.get(0).asInt() != Schema.SEAT_INTS || names.get(1).asInt() != Schema.ACTIONS) {
      throw new IllegalArgumentException("this visualizer and the models' engine are two versions");
    }
  }

  private static byte[] state(char kind, LiveBattle live) {
    ByteBuffer bytes =
        ByteBuffer.allocate(1 + 2 * (4 * Schema.SEAT_INTS + Schema.ACTIONS))
            .order(ByteOrder.LITTLE_ENDIAN);
    bytes.put((byte) kind);
    for (int seat = 0; seat < 2; seat++) {
      for (int value : live.observation(seat)) {
        bytes.putInt(value);
      }
      bytes.put(live.mask(seat));
    }
    return bytes.array();
  }

  private void write(byte[] bytes) {
    try {
      out.write(bytes);
      out.flush();
    } catch (IOException e) {
      throw new IllegalStateException("Clash Farmer's models are gone", e);
    }
  }

  /** Tells the models' process how the battle stands: 'R' it starts, 'E' it ended. */
  void tell(char kind, LiveBattle live) {
    byte[] bytes = state(kind, live);
    answer = null;
    asking.execute(() -> write(bytes));
  }

  /** Whether the decision that opens now is answered. Asks the first time, and never waits. */
  boolean ready(LiveBattle live) {
    if (answer == null) {
      byte[] bytes = state('D', live);
      answer =
          CompletableFuture.supplyAsync(
              () -> {
                write(bytes);
                try {
                  return new int[] {in.readInt(), in.readInt()};
                } catch (IOException e) {
                  throw new IllegalStateException("Clash Farmer's models are gone", e);
                }
              },
              asking);
    }
    return answer.isDone();
  }

  /** The two seats' actions. */
  int[] decide(LiveBattle live) {
    ready(live);
    try {
      return answer.get();
    } catch (InterruptedException | ExecutionException e) {
      Throwable why = e.getCause() == null ? e : e.getCause();
      throw new IllegalStateException(why.getMessage(), why);
    } finally {
      answer = null;
    }
  }

  @Override
  public void close() throws IOException {
    asking.shutdownNow();
    socket.close();
  }
}

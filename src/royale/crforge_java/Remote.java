/*
 * Part of Clash Farmer: what its CRForge section and crforge's own visualizer say to each other.
 * SPDX-License-Identifier: Apache-2.0
 */

package org.crforge.desktop.battle;

import com.badlogic.gdx.Gdx;
import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.Map;
import java.util.function.Consumer;

public final class Remote {

  private Remote() {}

  /** One JSON object a line on standard output. */
  public static void say(String event, String text) {
    try {
      System.out.println(new ObjectMapper().writeValueAsString(Map.of("event", event, "text", text)));
    } catch (JsonProcessingException e) {
      throw new IllegalStateException(e);
    }
  }

  /** Every line of standard input, on the window's thread. */
  public static void listen(Consumer<String> command) {
    Thread thread =
        new Thread(
            () -> {
              try (BufferedReader in =
                  new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8))) {
                for (String line = in.readLine(); line != null; line = in.readLine()) {
                  String given = line.trim();
                  Gdx.app.postRunnable(() -> command.accept(given));
                }
              } catch (IOException e) {
                say("remote", String.valueOf(e.getMessage()));
              }
            },
            "remote");
    thread.setDaemon(true);
    thread.start();
  }
}

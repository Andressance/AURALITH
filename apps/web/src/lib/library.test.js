import assert from "node:assert/strict";
import test from "node:test";
import { groupFederatedTracks } from "./library.js";

test("groups duplicate ISRCs and keeps one source per instance", () => {
  const groups = groupFederatedTracks(
    [{ id: 1, title: "Song", artist: "Artist", isrc: "US-ABC-12-00001" }],
    [
      {
        instance_id: "peer-00000001",
        instance_name: "Peer",
        playlist_id: 3,
        playlist_name: "Public A",
        latency_ms: 52,
        track: { id: 8, title: "Song", artist: "Artist", isrc: "USABC1200001" }
      },
      {
        instance_id: "peer-00000001",
        instance_name: "Peer",
        playlist_id: 5,
        playlist_name: "Public B",
        latency_ms: 52,
        track: { id: 8, title: "Song", artist: "Artist", isrc: "USABC1200001" }
      },
      {
        instance_id: "peer-00000002",
        instance_name: "Peer 2",
        playlist_id: 9,
        playlist_name: "Public C",
        latency_ms: 18,
        track: { id: 4, title: "Song", artist: "Artist", isrc: "USABC1200001" }
      }
    ]
  );

  assert.equal(groups.length, 1);
  assert.deepEqual(groups[0].sources.map((source) => source.type), [
    "local",
    "remote",
    "remote"
  ]);
  assert.deepEqual(
    groups[0].sources.filter((source) => source.type === "remote").map((source) => source.latency_ms),
    [18, 52]
  );
});

test("groups title and artist variants without an ISRC", () => {
  const groups = groupFederatedTracks(
    [{ id: 1, title: "Été", artist: "Artist" }],
    [{
      instance_id: "peer-00000001",
      instance_name: "Peer",
      playlist_id: 3,
      playlist_name: "Summer",
      latency_ms: 20,
      track: { id: 8, title: "ete", artist: "Artist" }
    }]
  );

  assert.equal(groups.length, 1);
  assert.equal(groups[0].sources.length, 2);
});

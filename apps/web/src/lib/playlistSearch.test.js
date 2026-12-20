import assert from "node:assert/strict";
import test from "node:test";
import {
  filterPlaylistTracks,
  foldSearchText,
  playlistTrackMatches
} from "./playlistSearch.js";

const track = (id, title, artist, album = "") => ({ id, title, artist, album });

const playlist = [
  track(1, "Niña de ayer", "Los Sol", "Verano"),
  track(2, "Morning Light", "Ana Pérez", "Despierta"),
  track(3, "Otra canción", "The Beatles", "Abbey Road")
];

test("an empty or blank query leaves the playlist as it was", () => {
  assert.deepEqual(filterPlaylistTracks(playlist, "").map((item) => item.id), [1, 2, 3]);
  assert.deepEqual(filterPlaylistTracks(playlist, "   ").map((item) => item.id), [1, 2, 3]);
  assert.equal(filterPlaylistTracks(playlist, "").length, playlist.length);
});

test("search ignores case and accents on title", () => {
  assert.deepEqual(filterPlaylistTracks(playlist, "nina").map((item) => item.id), [1]);
  assert.deepEqual(filterPlaylistTracks(playlist, "NIÑA").map((item) => item.id), [1]);
  assert.deepEqual(filterPlaylistTracks(playlist, "morning light").map((item) => item.id), [2]);
});

test("search matches artist and album without accents", () => {
  assert.deepEqual(filterPlaylistTracks(playlist, "perez").map((item) => item.id), [2]);
  assert.deepEqual(filterPlaylistTracks(playlist, "despierta").map((item) => item.id), [2]);
  assert.deepEqual(filterPlaylistTracks(playlist, "beatles").map((item) => item.id), [3]);
});

test("search matches any listed artist", () => {
  const collaborative = { id: 4, title: "Dúo", artists: [{ name: "Sofía" }, { name: "Ramón" }] };
  assert.equal(playlistTrackMatches(collaborative, "ramon"), true);
  assert.equal(playlistTrackMatches(collaborative, "sofia"), true);
});

test("search with no matches returns an empty list", () => {
  assert.deepEqual(filterPlaylistTracks(playlist, "zzz"), []);
});

test("search keeps the original playlist order and does not mutate it", () => {
  const copy = [...playlist];
  const result = filterPlaylistTracks(playlist, "a");
  assert.deepEqual(result.map((item) => item.id), [1, 2, 3]);
  assert.deepEqual(playlist, copy);
  assert.equal(foldSearchText("  Canción   NIÑA "), "cancion nina");
});

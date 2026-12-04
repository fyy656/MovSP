"""海报进度条：电影用自身进度，剧集用分集汇总。

剧集条目本身没有视频文件，film_progress 里不会有它的行，
所以卡片上的进度必须由分集聚合得出，否则剧集永远显示「没看过」。
"""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault('MOVSP_DATA_DIR', tempfile.mkdtemp(prefix='coverbar-test-'))

from movsp import library_store, storage


class CoverProgressTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp(prefix='coverbar-data-')
        cls._originals = []
        for module in (storage, library_store):
            previous = module.DATA_DIR
            for name, value in list(vars(module).items()):
                if isinstance(value, Path) and value.is_relative_to(previous):
                    cls._originals.append((module, name, value))
                    setattr(module, name, Path(cls.root) / value.relative_to(previous))

    @classmethod
    def tearDownClass(cls):
        for module, name, value in cls._originals:
            setattr(module, name, value)
        cls._originals = []

    def setUp(self):
        storage.ensure_seed_data()
        library_store._reset_ready()
        self.addCleanup(library_store._reset_ready)
        storage.save_preset({'id': 'p', 'name': 't', 'mode': 'form',
                             'form': {'scanner': {'minimum_size': 0}},
                             'task_concurrency': 1})

    def _scan(self, media, kind=None):
        kwargs = {'kind': kind} if kind else {}
        library = library_store.add_library(
            f'库{os.urandom(4).hex()}', 'p',
            [{'path': str(media), 'recursive': True}], **kwargs)
        job = library_store.start_scan(library['id'])
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if (library_store.get_scan(job['id']) or {}).get('status') in ('succeeded', 'failed'):
                break
            time.sleep(0.02)
        return library

    def _media(self, prefix):
        return Path(self.enterContext(
            tempfile.TemporaryDirectory(prefix=prefix, ignore_cleanup_errors=True)))

    def test_movie_progress_percent(self):
        media = self._media('bar-movie-')
        folder = media / 'Movie (2020)'
        folder.mkdir(parents=True)
        (folder / 'movie.mkv').write_bytes(b'x' * 1024)

        library = self._scan(media)
        film = library_store.list_films(library_id=library['id'])['items'][0]
        self.assertEqual(film['progress']['percent'], 0.0)
        self.assertFalse(film['progress']['finished'])

        library_store.save_progress(film['id'], 1800, 3600)
        after = library_store.get_film(film['id'], reconcile=False)
        self.assertEqual(after['progress']['percent'], 50.0)
        self.assertFalse(after['progress']['finished'])

    def test_movie_finished_flag(self):
        media = self._media('bar-done-')
        folder = media / 'Movie (2020)'
        folder.mkdir(parents=True)
        (folder / 'movie.mkv').write_bytes(b'x' * 1024)

        library = self._scan(media)
        film = library_store.list_films(library_id=library['id'])['items'][0]
        library_store.save_progress(film['id'], 3600, 3600)
        after = library_store.get_film(film['id'], reconcile=False)
        self.assertTrue(after['progress']['finished'])
        self.assertEqual(after['progress']['percent'], 100.0)

    def test_series_stats_counts_watched(self):
        """series_stats 要返回已看集数，供剧集卡片汇总进度。"""
        media = self._media('bar-series-')
        show = media / '某剧 (2020)'
        show.mkdir(parents=True)
        for season in (1, 2):
            sd = show / f'Season {season}'
            sd.mkdir()
            for ep in range(1, 5):
                (sd / f'S{season:02d}E{ep:02d}.mkv').write_bytes(b'x' * 1024)

        library = self._scan(media, kind='series')
        episodes = library_store.list_films(
            library_id=library['id'], kind='episode', limit=200)['items']
        self.assertEqual(len(episodes), 8)

        series = library_store.list_films(
            library_id=library['id'], kind='series')['items'][0]
        stats = library_store.series_stats(library['id']).get(series['id'])
        self.assertIsNotNone(stats)
        self.assertEqual(stats['episodes'], 8)
        self.assertEqual(stats['seasons'], 2)
        self.assertEqual(stats['watched'], 0)

        for episode in episodes[:4]:
            library_store.save_progress(episode['id'], 2400, 2400)

        stats = library_store.series_stats(library['id']).get(series['id'])
        self.assertEqual(stats['watched'], 4, '看完 4 集应计入 watched')

    def test_series_stats_without_progress_rows(self):
        """没有任何观看记录时不能因为 LEFT JOIN 出错或漏掉剧集。"""
        media = self._media('bar-noprog-')
        show = media / '某剧 (2021)'
        show.mkdir(parents=True)
        (show / 'S01E01.mkv').write_bytes(b'x' * 1024)
        (show / 'S01E02.mkv').write_bytes(b'x' * 1024)

        library = self._scan(media, kind='series')
        series = library_store.list_films(
            library_id=library['id'], kind='series')['items'][0]
        stats = library_store.series_stats(library['id']).get(series['id'])
        self.assertEqual(stats['episodes'], 2)
        self.assertEqual(stats['watched'], 0)


if __name__ == '__main__':
    unittest.main()

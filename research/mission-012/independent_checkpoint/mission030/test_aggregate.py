import unittest
from aggregate import score, summarize


def game(side, reward, done=True):
    return {'candidate_side':side,'final_native_reward0':reward,'done':done}


def pair(seed, games, mode='compare'):
    return {'deck':0,'seed':seed,'mode':mode,'games':games}


class AggregationTests(unittest.TestCase):
    def test_terminal_score(self):
        for side in (0,1):
            self.assertEqual(score(game(side,0)),.5)
            self.assertEqual(score(game(side,1)),float(side==0))
            self.assertEqual(score(game(side,-1)),float(side==1))
    def test_reject_invalid(self):
        for g in (game(0,0,False),game(0,2),game(2,1)):
            with self.assertRaises(ValueError):score(g)
    def test_duplicate_pair(self):
        p=pair(1,[game(0,1),game(1,-1)])
        with self.assertRaises(ValueError):summarize({'pairs':[p,p]})
    def test_require_swapped_seats(self):
        with self.assertRaises(ValueError):summarize({'pairs':[pair(1,[game(0,1),game(0,1)])]})
    def test_control_separate(self):
        s=summarize({'pairs':[pair(1,[game(0,1),game(1,-1)]),pair(2,[game(0,1),game(1,1)],'control')]})
        self.assertEqual((s['wins'],s['games'],s['controls'],s['score']),(2,2,2,1.))
    def test_control_must_balance(self):
        with self.assertRaises(ValueError):summarize({'pairs':[pair(1,[game(0,1),game(1,-1)]),pair(2,[game(0,1),game(1,-1)],'control')]})

if __name__=='__main__': unittest.main()

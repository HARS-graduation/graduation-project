import numpy as np

from fight_model.config import get_config
from fight_model.data import ClipLoader
from fight_model.pose import NUM_KEYPOINTS, FramePoses, assemble_pose
from fight_model.shortcut import roc_auc


def person(value, n=1):
    return np.full((n, NUM_KEYPOINTS, 3), value, np.float32)


def test_pose_slots_follow_track_ids_and_keep_the_biggest_people():
    frames = [
        FramePoses(np.concatenate([person(.1), person(.2), person(.3)]),
                   np.array([.30, .20, .01]), np.array([5, 9, 2])),
        FramePoses(np.concatenate([person(.2), person(.1)]),       # order swapped
                   np.array([.20, .30]), np.array([9, 5])),
        FramePoses(np.zeros((0, NUM_KEYPOINTS, 3), np.float32), np.zeros(0), None),
    ]
    kp, mask = assemble_pose(frames, max_people=2)
    assert kp.shape == (3, 2, NUM_KEYPOINTS, 3)
    assert np.allclose(kp[0, 0], .1) and np.allclose(kp[1, 0], .1)  # id 5 stays in slot 0
    assert np.allclose(kp[0, 1], .2) and np.allclose(kp[1, 1], .2)  # id 9 stays in slot 1
    assert mask.tolist() == [[True, True], [True, True], [False, False]]  # id 2 dropped


def test_pose_without_ids_ranks_by_area_and_pads():
    frames = [FramePoses(np.concatenate([person(.1), person(.2)]), np.array([.1, .5]), None)]
    kp, mask = assemble_pose(frames, max_people=3)
    assert np.allclose(kp[0, 0], .2) and mask.tolist() == [[True, True, False]]


def test_roc_auc():
    assert roc_auc([1, 2, 3, 4], [0, 0, 1, 1]) == 1.0
    assert roc_auc([4, 3, 2, 1], [0, 0, 1, 1]) == 0.0
    assert roc_auc([1, 1, 1, 1], [0, 1, 0, 1]) == 0.5
    assert roc_auc([0.1, 0.4, 0.35, 0.8], [0, 0, 1, 1]) == 0.75
    assert np.isnan(roc_auc([1, 2], [1, 1]))


def test_resolution_is_no_longer_visible_to_the_model(make_video):
    """Same scene filmed at 720p ('fight') and 240p ('non_fight') -> same input size,
    so input size cannot tell the classes apart."""
    loader = ClipLoader(get_config(num_frames=8))
    hi = loader.load(str(make_video("hi.avi", 1280, 720, 60, seed=3)), False)
    lo = loader.load(str(make_video("lo.avi", 320, 180, 60, seed=3)), False)
    assert hi.shape == lo.shape

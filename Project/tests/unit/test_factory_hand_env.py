"""Full-body Oli + dexterous-hand local MuJoCo env tests."""
from __future__ import annotations

import numpy as np
import pytest

from simulation.factory.hand_robot import ACTIVE_JOINT_NAMES, HAND_JOINT_NAMES


def test_active_joint_set_is_full_body_plus_hands():
    assert len(HAND_JOINT_NAMES) == 22
    assert len(ACTIVE_JOINT_NAMES) == 53
    assert not any("_tip" in n for n in ACTIVE_JOINT_NAMES)


@pytest.mark.parametrize("task", ["reach", "walk"])
def test_env_reset_and_random_steps(task):
    pytest.importorskip("mujoco")
    from model_training.envs.factory_hand_env import FactoryHandEnv

    env = FactoryHandEnv(task=task, num_envs=2, seed=0)
    assert env.num_obs == 181
    assert env.num_actions == 53
    assert env.model.nu == 63
    assert env.model.nq == 70
    obs, info = env.reset()
    assert obs.shape == (2, 181)
    assert np.isfinite(obs).all()
    rng = np.random.default_rng(0)
    for _ in range(5):
        obs, reward, done, info = env.step(rng.uniform(-1, 1, size=(2, 53)))
        assert obs.shape == (2, 181)
        assert reward.shape == (2,)
        assert done.shape == (2,)
        assert np.isfinite(obs).all() and np.isfinite(reward).all()
    env.close()

import ctypes

from tuxstudio import v4l2


def test_struct_sizes_match_the_kernel():
    assert ctypes.sizeof(v4l2.QueryCtrl) == 68
    assert ctypes.sizeof(v4l2.QueryMenu) == 44
    assert ctypes.sizeof(v4l2.Control) == 8


def test_ioctl_numbers_match_videodev2():
    assert v4l2.VIDIOC_G_CTRL == 0xC008561B
    assert v4l2.VIDIOC_S_CTRL == 0xC008561C
    assert v4l2.VIDIOC_QUERYCTRL == 0xC0445624
    assert v4l2.VIDIOC_QUERYMENU == 0xC02C5625


def test_apply_ignores_paths_that_are_not_video_devices():
    v4l2.apply("v4l2:/dev/video0", {"9963776": 1})
    v4l2.apply("/dev/video-does-not-exist", {"9963776": 1})

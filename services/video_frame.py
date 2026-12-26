"""One frame of a video as a JPEG, for its tile and its pin on the map: python -m services.video_frame <video> <jpeg> <longest side>.
services/photos.make_video_thumb runs it as a process of its own, so a file that upsets the decoder, or one that never ends, can't take the page that
saved it down too. PyAV brings FFmpeg's libraries in its wheel. Nothing else in Headwind decodes a video."""
import sys

AT_S = 0.5                                              # as the apps and the browser show one that has no thumbnail: the very first is often black
MAX_PIXELS = 8192 * 8192


def frame(path):
    """The picture half a second in, or the last of a shorter video, upright. None for a file with no picture."""
    import av
    with av.open(path) as video:
        stream = next(iter(video.streams.video), None)
        if stream is None or stream.codec_context.width * stream.codec_context.height > MAX_PIXELS:
            return None
        start, shown = None, None
        for shown in video.decode(stream):
            start = shown.time if start is None else start
            if (shown.time or 0) - (start or 0) >= AT_S:
                break
        return shown and shown.to_image().rotate(shown.rotation, expand=True)       # both count anticlockwise


def main(source, target, side):
    image = frame(source)
    if image is None:
        return 1
    image.thumbnail((int(side), int(side)))
    image.convert('RGB').save(target, 'JPEG', quality=80, optimize=True)
    return 0


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:]))

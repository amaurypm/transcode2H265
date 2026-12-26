#!/usr/bin/env python3
# -*- coding: utf-8 -*-
## A wrapper script to transcode video files to H265 in MKV format, using
## ffmpeg. Audio may be transcoded to aac (with optional loudness normalization)
## or copied (passthrough). Uses tqdm to display live overall (duration-based)
## and per-file transcoding progress, with ANSI terminal coloring.
##
## Amaury Pupo Merino
## amaury.pupo@gmail.com
##
## This script is released under GPL v3.
##

## Importing modules
import sys
import os
import time
import math
import random
import subprocess
import string
import argparse
from tqdm import tqdm


## Terminal color helpers
def _supports_color(stream=None):
    """Return True if ANSI color codes should be emitted for the target stream."""
    if os.environ.get("NO_COLOR") is not None:
        return False
    if os.environ.get("TERM") == "dumb":
        return False
    target = sys.stdout if stream is None else stream
    return hasattr(target, "isatty") and target.isatty()


_STDOUT_COLOR = _supports_color(sys.stdout)
_STDERR_COLOR = _supports_color(sys.stderr)

_ANSI = {
    "reset": "\033[0m",
    "bold": "\033[1m",
    "dim": "\033[2m",
    "red": "\033[31m",
    "green": "\033[32m",
    "yellow": "\033[33m",
    "blue": "\033[34m",
    "magenta": "\033[35m",
    "cyan": "\033[36m",
    "bold_red": "\033[1;31m",
    "bold_green": "\033[1;32m",
    "bold_yellow": "\033[1;33m",
    "bold_cyan": "\033[1;36m",
}


def colorize(text, style, stream=None):
    """Wrap text in ANSI SGR codes when the target stream supports color."""
    enabled = _STDERR_COLOR if stream is sys.stderr else (_STDOUT_COLOR if stream is None else _supports_color(stream))
    if not enabled or style not in _ANSI:
        return text
    return f"{_ANSI[style]}{text}{_ANSI['reset']}"


def _tqdm_write(text, style=None):
    """Write a colored line through tqdm without corrupting active progress bars."""
    tqdm.write(colorize(text, style) if style else text)


## Helper functions
def _parse_progress_seconds(line):
    """Parse elapsed output time in seconds from ffmpeg -progress pipe:1 output."""
    key, _, val = line.strip().partition("=")
    if key in ("out_time_us", "out_time_ms") and val.isdigit():
        # FFmpeg historically emits microseconds under both out_time_us and out_time_ms
        return int(val) / 1_000_000.0
    return None


## Classes
class Video:
    """Contains actual and proposed video information, and can transform itself."""

    def __init__(self, filename):
        self.__in_filename = filename
        self.__in_ok = False
        self.__transcoding_options_set = False
        self.__check_input_file()

    def __check_input_file(self):
        """Check if input is a proper video file."""
        self.__in_ok = False
        try:
            result = subprocess.run(
                [
                    "ffprobe",
                    "-analyzeduration",
                    "100M",
                    "-probesize",
                    "100M",
                    "-v",
                    "error",
                    "-select_streams",
                    "v",
                    "-show_entries",
                    "stream=codec_type",
                    "-of",
                    "default=noprint_wrappers=1:nokey=1",
                    self.__in_filename,
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            if "video" in result.stdout:
                self.__in_ok = True

        except subprocess.CalledProcessError as e:
            _tqdm_write(f"Command failed with error: {e}", "bold_red")
            if e.stderr:
                _tqdm_write(f"Standard Error: {e.stderr}", "red")

        except FileNotFoundError:
            _tqdm_write("Error: The command was not found. Please check the command name and path.", "bold_red")

        except Exception as e:
            _tqdm_write(f"An unexpected error occurred: {e}", "bold_red")

    def get_video_codec(self):
        """Get the codec name of the first video stream."""
        if not self.__in_ok:
            return None

        try:
            result = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-select_streams",
                    "v:0",
                    "-show_entries",
                    "stream=codec_name",
                    "-of",
                    "default=noprint_wrappers=1:nokey=1",
                    self.__in_filename,
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            return result.stdout.strip()

        except Exception as e:
            _tqdm_write(f"Error fetching video codec: {e}", "bold_red")
            return None

    def get_duration_seconds(self):
        """Get the input video duration in seconds using ffprobe."""
        if not self.__in_ok:
            return None

        try:
            result = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "default=noprint_wrappers=1:nokey=1",
                    self.__in_filename,
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            val = result.stdout.strip()
            if val and val != "N/A":
                duration = float(val)
                if duration > 0:
                    return duration
        except Exception:
            pass

        return None

    def __get_max_audio_channels(self):
        """Get the maximum number of channels in any of the audio streams."""
        n_channels = 2

        if os.path.isfile(self.__in_filename):
            try:
                result = subprocess.run(
                    [
                        "ffprobe",
                        "-analyzeduration",
                        "100M",
                        "-probesize",
                        "100M",
                        "-v",
                        "error",
                        "-select_streams",
                        "a",
                        "-show_entries",
                        "stream=channels",
                        "-of",
                        "default=noprint_wrappers=1:nokey=1",
                        self.__in_filename,
                    ],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                for line in result.stdout.split('\n'):
                    line = line.strip()
                    try:
                        stream_n_channels = int(line)
                        if stream_n_channels > n_channels:
                            n_channels = stream_n_channels
                    except ValueError:
                        pass

            except subprocess.CalledProcessError as e:
                _tqdm_write(f"Command failed with error: {e}", "bold_red")
                if e.stderr:
                    _tqdm_write(f"Standard Error: {e.stderr}", "red")

            except FileNotFoundError:
                _tqdm_write("Error: The command was not found. Please check the command name and path.", "bold_red")

            except Exception as e:
                _tqdm_write(f"An unexpected error occurred: {e}", "bold_red")

        return n_channels

    def is_ok(self):
        """Returns True if video file exists and it is actually a video."""
        return self.__in_ok

    def get_output_filename(self, postfix):
        """Compute the expected output MKV filename for a given postfix."""
        return os.path.splitext(self.__in_filename)[0] + postfix + '.mkv'

    def set_transcoding_options(
        self,
        preset,
        crf,
        audio_codec,
        aac_audio_bitrate_per_channel,
        postfix,
        threads,
        normalize_audio=False,
    ):
        if self.__in_ok:
            self.__preset = preset
            self.__CRF = str(crf)
            self.__audio_codec = audio_codec
            self.__normalize_audio = normalize_audio
            self.__max_audio_channels = self.__get_max_audio_channels()
            self.__aac_audio_bitrate = str(self.__max_audio_channels * aac_audio_bitrate_per_channel) + 'k'
            self.__ffmpeg_output_ext = '.mkv'
            self.__output_postfix = postfix
            self.__ffmpeg_output = os.path.splitext(self.__in_filename)[0] + self.__output_postfix + self.__ffmpeg_output_ext
            self.__threads = threads
            self.__transcoding_options_set = True

    def transcode(self, bar_position=1, total_pbar=None, known_duration=None):
        if self.__transcoding_options_set:
            # Check if output file already exists
            if os.path.exists(self.__ffmpeg_output):
                return "exists"

            cmd_line_list = [
                "ffmpeg",
                "-analyzeduration",
                "100M",
                "-probesize",
                "100M",
                "-i",
                self.__in_filename,
                "-c:v",
                "libx265",
                "-preset",
                self.__preset,
                "-crf",
                self.__CRF,
                "-pix_fmt",
                "yuv420p10le",
            ]

            if self.__audio_codec == "copy":
                if self.__normalize_audio:
                    _tqdm_write(
                        f"WARNING: Audio normalization requested for '{self.__in_filename}', "
                        "but --audio-codec is set to 'copy'. Proceeding without audio normalization.",
                        "yellow",
                    )
                cmd_line_list += ["-c:a", "copy"]

            elif self.__audio_codec == "aac":
                cmd_line_list += ["-c:a", "aac", "-b:a", "{}".format(self.__aac_audio_bitrate)]
                if self.__normalize_audio:
                    cmd_line_list += ["-filter:a", "loudnorm=I=-16:TP=-1.5:LRA=11"]

            cmd_line_list += ["-c:s", "copy", "-map", "0"]

            if self.__threads > 0:
                cmd_line_list += ["-threads", str(self.__threads)]

            # Suppress verbose ffmpeg banner/stats and emit structured progress to stdout
            cmd_line_list += [
                "-nostats",
                "-loglevel",
                "error",
                "-progress",
                "pipe:1",
                "-n",
                self.__ffmpeg_output,
            ]

            _tqdm_write(" ".join(cmd_line_list), "cyan")

            duration = known_duration if known_duration is not None else self.get_duration_seconds()
            display_duration = int(math.ceil(duration)) if duration is not None else None
            last_sec = 0

            try:
                with subprocess.Popen(
                    cmd_line_list,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    bufsize=1,
                ) as process:
                    with tqdm(
                        total=display_duration,
                        desc=os.path.basename(self.__ffmpeg_output),
                        unit="s",
                        position=bar_position,
                        dynamic_ncols=True,
                        leave=False,
                        colour="blue",
                        bar_format="{l_bar}{bar}| {n_fmt}/{total_fmt}s [{elapsed}<{remaining}, {rate_fmt}{postfix}]",
                    ) as pbar:
                        if process.stdout is not None:
                            for line in process.stdout:
                                line = line.strip()
                                if line.startswith("speed="):
                                    speed = line.split("=", 1)[1].strip()
                                    if speed:
                                        pbar.set_postfix_str(speed, refresh=False)
                                    continue

                                pos = _parse_progress_seconds(line)
                                if pos is not None:
                                    # Round up to whole seconds so the displayed count has fixed width
                                    pos_sec = int(math.ceil(pos))
                                    if display_duration is not None and pos_sec > display_duration:
                                        pos_sec = display_duration
                                    if pos_sec > last_sec:
                                        delta = pos_sec - last_sec
                                        pbar.update(delta)
                                        if total_pbar is not None:
                                            total_pbar.update(delta)
                                        last_sec = pos_sec

                                if line == "progress=end" and display_duration is not None:
                                    remaining = display_duration - last_sec
                                    if remaining > 0:
                                        pbar.update(remaining)
                                        if total_pbar is not None:
                                            total_pbar.update(remaining)
                                        last_sec = display_duration

                        stderr_out = process.stderr.read() if process.stderr is not None else ""
                        returncode = process.wait()

                if returncode != 0:
                    # Ensure total bar reflects completion of the attempted file's duration on error
                    if total_pbar is not None and display_duration is not None and last_sec < display_duration:
                        total_pbar.update(display_duration - last_sec)
                    _tqdm_write(f"ERROR: ffmpeg exited with code {returncode} for '{self.__in_filename}'.", "bold_red")
                    if stderr_out.strip():
                        _tqdm_write(stderr_out.strip(), "red")
                    return False

                return True

            except subprocess.CalledProcessError as e:
                _tqdm_write(f"Command failed with error: {e}", "bold_red")
                if e.stderr:
                    _tqdm_write(f"Standard Error: {e.stderr}", "red")

            except FileNotFoundError:
                _tqdm_write("Error: The command was not found. Please check the command name and path.", "bold_red")

            except Exception as e:
                _tqdm_write(f"An unexpected error occurred: {e}", "bold_red")

        return False


class Reporter:
    """Holds information about the transcoding process and elaborates a final report."""

    def __init__(self):
        self.__files_ok_counter = 0
        self.__files_with_error = []
        self.__ignored_files = []
        self.__skipped_existing_files = []
        self.__skipped_codec_files = []

    def count_file_ok(self):
        self.__files_ok_counter += 1

    def add_file_with_errors(self, filename):
        self.__files_with_error.append(filename)

    def add_ignored_file(self, filename):
        self.__ignored_files.append(filename)

    def add_skipped_existing_file(self, filename):
        self.__skipped_existing_files.append(filename)

    def add_skipped_codec_file(self, filename, codec):
        self.__skipped_codec_files.append((filename, codec))

    def print_final_report(self):
        """Print report after all transcoding is made."""
        divider = colorize(75 * '=', "dim")
        print('\n' + colorize('==== Transcoding finished ====', "bold_cyan"))

        if self.__ignored_files:
            print(colorize('== The following files were ignored (invalid video): ==', "yellow"))
            for filename in self.__ignored_files:
                print('\t* {}'.format(colorize(filename, "yellow")))
            print(divider)
            print('\n')

        if self.__skipped_existing_files:
            print(colorize('== The following files were skipped (output already exists): ==', "dim"))
            for filename in self.__skipped_existing_files:
                print('\t* {}'.format(colorize(filename, "dim")))
            print(divider)
            print('\n')

        if self.__skipped_codec_files:
            print(colorize('== The following files were skipped (ignored video codec): ==', "dim"))
            for filename, codec in self.__skipped_codec_files:
                print('\t* {} [Codec: {}]'.format(colorize(filename, "dim"), colorize(codec, "yellow")))
            print(divider)
            print('\n')

        if self.__files_with_error:
            print(colorize('== There were errors transcoding the files: ==', "bold_red"))
            for filename in self.__files_with_error:
                print('\t* {}'.format(colorize(filename, "red")))
            print(divider)
            print('\n')

        print(colorize('==== Final report ====', "bold_cyan"))

        ok_count = self.__files_ok_counter
        ok_label = ' file' if ok_count == 1 else ' files'
        ok_line = f'\t {ok_count}{ok_label} transcoded OK.\n'
        ok_style = "bold_green" if ok_count > 0 else None

        exist_count = len(self.__skipped_existing_files)
        exist_label = ' file' if exist_count == 1 else ' files'
        exist_line = f'\t {exist_count:d}{exist_label} skipped (already existed).\n'
        exist_style = "dim" if exist_count > 0 else None

        codec_count = len(self.__skipped_codec_files)
        codec_label = ' file' if codec_count == 1 else ' files'
        codec_line = f'\t {codec_count:d}{codec_label} skipped (ignored codec).\n'
        codec_style = "dim" if codec_count > 0 else None

        err_count = len(self.__files_with_error)
        err_label = ' file' if err_count == 1 else ' files'
        err_line = f'\t {err_count:d}{err_label} with errors.\n'
        err_style = "bold_red" if err_count > 0 else None

        output = (
            colorize(ok_line, ok_style)
            + colorize(exist_line, exist_style)
            + colorize(codec_line, codec_style)
            + colorize(err_line, err_style)
        )

        sys.stdout.write(output)
        print(divider)
        print('\n')


def check_the_required_programs():
    if os.system("ffmpeg -h > /dev/null 2>&1"):
        sys.stderr.write(
            colorize(
                "ERROR: ffmpeg is not installed in your system.\nThis script can not work properly without it.\n\n",
                "bold_red",
                stream=sys.stderr,
            )
        )
        exit()


def print_duration(seconds):
    output = ''
    seconds_per_minute = 60
    seconds_per_hour = 60 * seconds_per_minute
    seconds_per_day = 24 * seconds_per_hour

    days = int(seconds / seconds_per_day)
    hours = int((seconds % seconds_per_day) / seconds_per_hour)
    minutes = int((seconds % seconds_per_hour) / seconds_per_minute)
    seconds = seconds % 60

    if days:
        output += '{:d}'.format(days)
        output += ' day ' if days == 1 else ' days '

    if hours:
        output += '{:2d}'.format(hours)
        output += ' hour ' if hours == 1 else ' hours '

    if minutes:
        output += '{:2d}'.format(minutes)
        output += ' minute ' if minutes == 1 else ' minutes '

    if seconds:
        output += '{:4.2f}'.format(seconds)
        output += ' second ' if seconds == 1 else ' seconds '

    return output.strip()


def dstring2dint(duration_string):
    hours, minutes, seconds = duration_string.split(':')
    hours, minutes, seconds = int(hours), int(minutes), int(round(float(seconds)))
    duration_seconds = 3600 * hours + 60 * minutes + seconds
    return duration_seconds


def random_string(length=10):
    rand_string = ''
    for letter in random.sample(string.ascii_lowercase + string.ascii_uppercase + string.digits, length):
        rand_string += letter
    return rand_string


def run_script():
    """Function to be called to actually run the script."""
    check_the_required_programs()
    initial_time = time.time()
    parser = argparse.ArgumentParser(
        description=(
            "A wrapper script to transcode video files to H265 in MKV format, using ffmpeg. "
            "Audio may be transcoded to aac (with optional loudness normalization) or copied (passthrough). "
            "All internal subtitles are copied. Metadata is preserved."
        )
    )
    parser.add_argument('video', nargs='+', help='Input video file(s).')
    parser.add_argument(
        '-p', '--preset',
        default='slow',
        choices=["ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow"],
        help='X265 preset [default: %(default)s].',
    )
    parser.add_argument(
        '-q', '--crf',
        type=int,
        default=26,
        help=(
            'CRF value [default: %(default)s]. Determines the output video quality. '
            'Smaller values gives better qualities and bigger file sizes, bigger values result in less quality '
            'and smaller file sizes. Default value results in a nice quality/size ratio. '
            'CRF values should be in the range of 0 to 51.'
        ),
    )
    parser.add_argument(
        '-a', '--audio-codec',
        choices=["aac", "copy"],
        default='aac',
        help=(
            'Output audio codec. You may transcode all input audio streams into aac '
            '(preserving their channels), or copy the input streams as they are [default: %(default)s].'
        ),
    )
    parser.add_argument(
        '-b', '--aac_audio_bitrate_per_channel',
        type=int,
        default=96,
        help=(
            'AAC audio bitrate per channel (in kb/s) [default: %(default)s]. '
            'Ignored if audio codec not aac. Maximum audio bitrate is determined by the audio stream with more channels.'
        ),
    )
    parser.add_argument(
        '-n', '--normalize-audio',
        action='store_true',
        default=False,
        help=(
            'Normalize audio loudness using FFmpeg loudnorm filter (I=-16 LUFS, TP=-1.5 dBTP, LRA=11 LU) '
            '[default: %(default)s]. Only applies when --audio-codec is aac.'
        ),
    )
    parser.add_argument(
        '-x', '--filename-postfix',
        default='_h265',
        help='Postfix to be added to newly created H.265 video files [default: %(default)s].',
    )
    parser.add_argument(
        '-t', '--threads',
        type=int,
        default=0,
        help=(
            'Indicates the number of processor cores the script will use. 0 indicates to use as many as possible, '
            'or current libx265 library defaults [default: %(default)s]. ffmpeg may or may not respect this.'
        ),
    )
    parser.add_argument(
        '-s', '--skip-codecs',
        type=lambda s: s.split(','),
        default=[],
        help='Comma-separated list of video codecs to skip (e.g., hevc,h264). Files matching these codecs will not be transcoded.',
    )
    parser.add_argument(
        '-v', '--version',
        action='version',
        version='5.0.0',
        help="Show program's version number and exit.",
    )

    args = parser.parse_args()

    if args.crf < 0 or args.crf > 51:
        parser.error('CRF values should be in the range of 0 to 51.')

    if args.threads < 0:
        parser.error('The number of threads must be 0 or positive.')

    reporter = Reporter()

    # Pre-scan input files to validate, filter skips, and compute total integer duration
    queue = []
    total_duration = 0
    all_durations_known = True

    for filename in args.video:
        video = Video(filename)
        if not video.is_ok():
            print(colorize(f"File '{filename}' is not a proper video file.", "yellow"))
            reporter.add_ignored_file(filename)
            continue

        current_codec = video.get_video_codec()
        if current_codec in args.skip_codecs:
            print(colorize(f"Skipping: Video '{filename}' uses an ignored codec ({current_codec}).", "dim"))
            reporter.add_skipped_codec_file(filename, current_codec)
            continue

        output_path = video.get_output_filename(args.filename_postfix)
        if os.path.exists(output_path):
            print(colorize(f"Skipping: Output file for '{filename}' already exists.", "dim"))
            reporter.add_skipped_existing_file(filename)
            continue

        duration = video.get_duration_seconds()
        if duration is None:
            all_durations_known = False
        else:
            total_duration += int(math.ceil(duration))

        queue.append((filename, video, duration))

    if queue:
        total_target = total_duration if (all_durations_known and total_duration > 0) else None
        with tqdm(
            total=total_target,
            desc="Total progress",
            unit="s",
            position=0,
            dynamic_ncols=True,
            leave=True,
            colour="cyan",
            bar_format="{l_bar}{bar}| {n_fmt}/{total_fmt}s [{elapsed}<{remaining}, {rate_fmt}{postfix}]",
        ) as total_pbar:
            for idx, (filename, video, duration) in enumerate(queue, start=1):
                total_pbar.set_postfix_str(f"file {idx}/{len(queue)}", refresh=False)

                video.set_transcoding_options(
                    args.preset,
                    str(args.crf),
                    args.audio_codec,
                    args.aac_audio_bitrate_per_channel,
                    args.filename_postfix,
                    args.threads,
                    args.normalize_audio,
                )

                status = video.transcode(
                    bar_position=1,
                    total_pbar=total_pbar,
                    known_duration=duration,
                )

                if status is True:
                    reporter.count_file_ok()
                    _tqdm_write(f"Done: '{filename}'", "bold_green")
                elif status == "exists":
                    _tqdm_write(f"Skipping: Output file for '{filename}' already exists.", "dim")
                    reporter.add_skipped_existing_file(filename)
                else:
                    reporter.add_file_with_errors(filename)

    reporter.print_final_report()

    final_time = time.time()

    print('Work finished in {}.'.format(colorize(print_duration(final_time - initial_time), "bold_cyan")))
    print(colorize('Exiting OK.', "bold_green"))


## Running the script
if __name__ == "__main__":
    run_script()
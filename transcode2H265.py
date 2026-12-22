#!/usr/bin/env python3
# -*- coding: utf-8 -*-
## A wrapper script to transcode video files to H265 in MKV format, using
## ffmpeg. Audio may be transcoded to aac (with optional loudness normalization)
## or copied (passthrough). 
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
import random
import subprocess
import string
import argparse


## Classes
class Video:
    """Contains actual and proposed video information, and can transform itself.
    
    """
    def __init__(self,filename):
        self.__in_filename=filename       
        self.__in_ok=False
        self.__check_input_file()

    def __check_input_file(self):
        """Check if input is a proper video file

        """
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
                        self.__in_filename
                     ],
                    capture_output=True,
                    text=True,
                    check=True  # Raise a CalledProcessError if the command returns a non-zero exit code
                )
                if "video" in result.stdout:
                    self.__in_ok = True

        except subprocess.CalledProcessError as e:
            print(f"Command failed with error: {e}")
            print(f"Standard Error: {e.stderr}")

        except FileNotFoundError:
            print("Error: The command was not found. Please check the command name and path.")

        except Exception as e:
            print(f"An unexpected error occurred: {e}")

    def get_video_codec(self):
        """Get the codec name of the first video stream.
        
        """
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
                    self.__in_filename
                 ],
                capture_output=True,
                text=True,
                check=True
            )
            return result.stdout.strip()

        except Exception as e:
            print(f"Error fetching video codec: {e}")
            return None


    def __get_max_audio_channels(self):
        """Get the maximum number of channels in any of the audio streams.

        """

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
                        self.__in_filename
                     ],
                    capture_output=True,
                    text=True,
                    check=True  # Raise a CalledProcessError if the command returns a non-zero exit code
                )
                for line in result.stdout.split('\n'):
                    line=line.strip()
                    try:
                        stream_n_channels = int(line)
                        if stream_n_channels > n_channels:
                            n_channels = stream_n_channels

                    except:
                        pass

            except subprocess.CalledProcessError as e:
                print(f"Command failed with error: {e}")
                print(f"Standard Error: {e.stderr}")

            except FileNotFoundError:
                print("Error: The command was not found. Please check the command name and path.")

            except Exception as e:
                print(f"An unexpected error occurred: {e}")


        return n_channels
                

    def is_ok(self):
        """Returns true is video file exist and it is actually a video.
        
        """
        return self.__in_ok
    
               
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
            self.__ffmpeg_output_ext='.mkv'
            self.__output_postfix = postfix
            self.__ffmpeg_output=os.path.splitext(self.__in_filename)[0] + self.__output_postfix + self.__ffmpeg_output_ext
            self.__threads = threads
            self.__transcoding_options_set = True
                        
    def transcode(self):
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
                "yuv420p10le"
            ]
            
            if self.__audio_codec == "copy":
                if self.__normalize_audio:
                    sys.stderr.write(
                        f"WARNING: Audio normalization requested for '{self.__in_filename}', "
                        "but --audio-codec is set to 'copy'. Proceeding without audio normalization.\n"
                    )
                cmd_line_list += ["-c:a", "copy"]

            elif self.__audio_codec == "aac":
                cmd_line_list += ["-c:a", "aac", "-b:a", "{}".format(self.__aac_audio_bitrate)]
                if self.__normalize_audio:
                    cmd_line_list += ["-filter:a", "loudnorm=I=-16:TP=-1.5:LRA=11"]

            cmd_line_list += ["-c:s", "copy", "-map", "0"]

            if self.__threads > 0:
                cmd_line_list += [
                    "-threads",
                    str(self.__threads)
                ]

            # Replaced "-y" (overwrite) with "-n" (never overwrite)
            cmd_line_list += ["-n", self.__ffmpeg_output]

            print(*cmd_line_list)
            
            try:
                with subprocess.Popen(cmd_line_list, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1) as process:
                    for line in process.stdout:
                        if 'frame=' in line:
                            print(line.strip(), end='\r')
                        else:
                            print(line.strip())

                    process.wait()

                return True
            
            except subprocess.CalledProcessError as e:
                print(f"Command failed with error: {e}")
                print(f"Standard Error: {e.stderr}")

            except FileNotFoundError:
                print("Error: The command was not found. Please check the command name and path.")

            except Exception as e:
                print(f"An unexpected error occurred: {e}")
        
        return False
    
class Reporter:
    """Holds information about the transcoding process and elaborate a final report.
    
    """
    def __init__(self):
        self.__files_ok_counter=0
        self.__files_with_error=[]
        self.__ignored_files=[]
        self.__skipped_existing_files=[]
        self.__skipped_codec_files=[]
        
    def count_file_ok(self):
        self.__files_ok_counter+=1
        
    def add_file_with_errors(self,filename):
        self.__files_with_error.append(filename)
        
    def add_ignored_file(self,filename):
        self.__ignored_files.append(filename)
        
    def add_skipped_existing_file(self,filename):
        self.__skipped_existing_files.append(filename)
        
    def add_skipped_codec_file(self, filename, codec):
        self.__skipped_codec_files.append((filename, codec))
        
    def print_final_report(self):
        """Print report after all transcoding is made.
        """
        print('\n==== Transcoding finished ====')
        
        if self.__ignored_files:
            print ('== The following files were ignored (invalid video): ==')
            for filename in self.__ignored_files:
                print('\t* {}'.format(filename))
            print(75*'=')
            print('\n')

        if self.__skipped_existing_files:
            print ('== The following files were skipped (output already exists): ==')
            for filename in self.__skipped_existing_files:
                print('\t* {}'.format(filename))
            print(75*'=')
            print('\n')

        if self.__skipped_codec_files:
            print ('== The following files were skipped (ignored video codec): ==')
            for filename, codec in self.__skipped_codec_files:
                print('\t* {} [Codec: {}]'.format(filename, codec))
            print(75*'=')
            print('\n')
            
        if self.__files_with_error:
            print('== There were errors transcoding the files: ==')
            for filename in self.__files_with_error:
                print('\t* {}'.format(filename))
            print(75*'=')
            print('\n')
            
        print('==== Final report ====')
        output = '\t {}'.format(self.__files_ok_counter)
        if self.__files_ok_counter == 1:
            output += ' file'
        else:
            output += ' files'
        output += ' transcoded OK.\n'
        
        output += '\t {:d}'.format(len(self.__skipped_existing_files))
        if len(self.__skipped_existing_files) == 1:
            output += ' file'
        else:
            output += ' files'
        output+=' skipped (already existed).\n'

        output += '\t {:d}'.format(len(self.__skipped_codec_files))
        if len(self.__skipped_codec_files) == 1:
            output += ' file'
        else:
            output += ' files'
        output+=' skipped (ignored codec).\n'

        output += '\t {:d}'.format(len(self.__files_with_error))
        if len(self.__files_with_error) == 1:
            output += ' file'
        else:
            output += ' files'
        output+=' with errors.\n'
        
        sys.stdout.write(output)
        print(75*'=')
        print('\n')


def check_the_required_programs():
    if os.system("ffmpeg -h > /dev/null 2>&1"):
        sys.stderr.write("ERROR: ffmpeg is not installed in your system.\nThis script can not work properly without it.\n\n")
        exit()
        
def print_duration(seconds):
    output=''
    seconds_per_minute=60
    seconds_per_hour=60*seconds_per_minute
    seconds_per_day=24*seconds_per_hour
    
    days=int(seconds/seconds_per_day)
    hours=int((seconds % seconds_per_day)/seconds_per_hour)
    minutes=int((seconds % seconds_per_hour)/seconds_per_minute)
    seconds=seconds%60
    
    if days:
        #output+=('%d' % (days))
        output+=('{:d}'.format(days))
        if days==1:
            output+=' day '
            
        else:
            output+=' days '
            
    if hours:
        #output+=('%2d' % (hours))
        output+=('{:2d}'.format(hours))
        if hours==1:
            output+=' hour '
            
        else:
            output+=' hours '
            
    if minutes:
        #output+=('%2d' % (minutes))
        output+=('{:2d}'.format(minutes))
        if minutes==1:
            output+=' minute '
            
        else:
            output+=' minutes '
            
    if seconds:
        #output+=('%4.2f' % (seconds))
        output+='{:4.2f}'.format(seconds)
        if seconds==1:
            output+=' second '
            
        else:
            output+=' seconds '
                
    return output.strip()


def dstring2dint(duration_string):
    hours,minutes,seconds=duration_string.split(':')
    hours,minutes,seconds=int(hours),int(minutes),int(round(float(seconds)))
    duration_seconds=3600*hours+60*minutes+seconds
    return duration_seconds

def random_string(length = 10):
    rand_string = ''
    for letter in random.sample(string.ascii_lowercase + string.ascii_uppercase + string.digits, length):
        rand_string += letter

    return rand_string

def run_script():
    """Function to be called to actually run the script.
    
    """
    check_the_required_programs()
    initial_time=time.time()
    parser=argparse.ArgumentParser(description="A wrapper script to transcode video files to H265 in MKV format, using ffmpeg. Audio may be transcoded to aac (with optional loudness normalization) or copied (passthrough). All internal subtitles are copied. Metadata is preserved.")
    parser.add_argument('video', nargs='+', help='Input video file(s).')
    parser.add_argument('-p', '--preset', default='slow', choices=["ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow"], help='X265 preset [default: %(default)s].')
    parser.add_argument('-q', '--crf', type=int, default=26, help='CRF value [default: %(default)s]. Determines the output video quality. Smaller values gives better qualities and bigger file sizes, bigger values result in less quality and smaller file sizes. Default value results in a nice quality/size ratio. CRF values should be in the range of 0 to 51.')
    parser.add_argument('-a', '--audio-codec', choices=["aac", "copy"], default='aac', help='Output audio codec. You may transcode all input audio streams into aac (preserving their channels), or copy the input streams as they are [default: %(default)s].')
    parser.add_argument('-b', '--aac_audio_bitrate_per_channel', type=int, default=96, help='AAC audio bitrate per channel (in kb/s) [default: %(default)s]. Ignored if audio codec not aac. Maximum audio bitrate is determined by the audio stream with more channels.')
    parser.add_argument('-n', '--normalize-audio', action='store_true', default=False, help='Normalize audio loudness using FFmpeg loudnorm filter (I=-16 LUFS, TP=-1.5 dBTP, LRA=11 LU) [default: %(default)s]. Only applies when --audio-codec is aac.')
    parser.add_argument('-x', '--filename-postfix', default='_h265', help='Postfix to be added to newly created H.265 video files [default: %(default)s].')
    parser.add_argument('-t', '--threads', type=int, default=0, help='Indicates the number of processor cores the script will use. 0 indicates to use as many as possible, or current libx265 library defaults [default: %(default)s]. ffmpeg may or may not respect this.')
    parser.add_argument('-s', '--skip-codecs', type=lambda s: s.split(','), default=[], help='Comma-separated list of video codecs to skip (e.g., hevc,h264). Files matching these codecs will not be transcoded.')
    parser.add_argument('-v', '--version', action='version', version='4.1.0', help="Show program's version number and exit.")
    
    args=parser.parse_args()

    if args.crf < 0 or args.crf > 51:
        parser.error('CRF values should be in the range of 1 to 50.')
        
    if args.threads < 0:
        parser.error('The number of threads must be 0 or positive.')

    reporter=Reporter()
    file_counter=0
    for filename in args.video:
        file_counter+=1        
        print('\n==== Transcoding file {:d}/{:d} ===='.format(file_counter,len(args.video)))
        video=Video(filename)
        if not video.is_ok():
            sys.stderr.write("File {} is not a proper video file.\n".format(filename))
            reporter.add_ignored_file(filename)
            continue
            
        current_codec = video.get_video_codec()
        if current_codec in args.skip_codecs:
            print(f"Skipping: Video '{filename}' uses an ignored codec ({current_codec}).")
            reporter.add_skipped_codec_file(filename, current_codec)
            print(75*'=')
            continue
        
        video.set_transcoding_options(
            args.preset,
            str(args.crf),
            args.audio_codec,
            args.aac_audio_bitrate_per_channel,
            args.filename_postfix,
            args.threads,
            args.normalize_audio,
        )
        
        status = video.transcode()
        
        if status == True:
            reporter.count_file_ok()
        elif status == "exists":
            print(f"Skipping: Output file for '{filename}' already exists.")
            reporter.add_skipped_existing_file(filename)
        else:
            reporter.add_file_with_errors(filename)
            
        print(75*'=')
            
    reporter.print_final_report()
        
    final_time=time.time()
    
    print('Work finished in {}.'.format(print_duration(final_time-initial_time)))
    print('Exiting OK.')
    
## Running the script
if __name__ == "__main__":
    run_script()
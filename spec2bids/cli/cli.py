import argparse
import subprocess
import json
from glob import glob
import os
import tempfile
import shutil


def parse_args():
    # parse CLI arguments
    parser = argparse.ArgumentParser(description="Convert MRS data to BIDS using spec2nii")
    parser.add_argument("-p", "--participant", nargs="?", type=str, help="Participant label, e.g. \'042\' for sub-042")
    parser.add_argument("-d", "--directory", nargs="?", type=str, help="Directory to MRS data for the selected participant")
    parser.add_argument("-s", "--session", type=str, help="Optional session label")
    parser.add_argument("-c", "--config", nargs="?", type=str, help="Path to configuration file in .json format")
    parser.add_argument("-o", "--output_dir", nargs="?", type=str, help="Path output directory")
    return parser.parse_args()


def read_config_file(config_file):
    with open(config_file, "r") as fp:
        config = json.load(fp)
    config["spec2nii_args"] = config.get("spec2nii_args", "-h")
    return config


def list_mrs_files(mrs_directory):
    return glob(os.path.join(mrs_directory, "*"))


def run_subcommand(command, verbosity=False):
    result = subprocess.run(command.split(' '), capture_output=True, text=True)
    if verbosity:
        print("stdout:", result.stdout)
        if result.returncode != 0:
            print("An error occurred:", result.stderr)
        else:
            print("Command executed successfully:", result.stdout)




def get_custom_entities(config, json_file):
    with open(json_file, "r") as fp:
        metadata = json.load(fp)

    matches = []
    for description in config["descriptions"]:
        description_is_matching = True
        for criteria_key in description["criteria"].keys():
            if criteria_key in metadata.keys():
                if not metadata[criteria_key] == description["criteria"][criteria_key]:
                    description_is_matching = False
            else:
                raise ValueError(f"Criteria key in config file named {criteria_key} is invalid.")

        if description_is_matching:
            matches.append(description["custom_entities"])

    custom_entities = None

    if len(matches) == 0:
        raise ValueError(f"No match found in {json_file}, check your config file.")
    elif len(matches) == 1:
        custom_entities = matches[0]
    elif len(matches) > 1:
        raise ValueError(f"More that one matching file found, check your config file.")

    return custom_entities


def main():
    args = parse_args()

    output_dir = args.output_dir
    sub = args.participant
    ses = args.session

    config = read_config_file(args.config)
    mrs_files = list_mrs_files(args.directory)

    output_dir = os.path.join(output_dir, f"sub-{sub}")
    if ses:
        output_dir = os.path.join(output_dir, f"ses-{ses}")
    output_dir = os.path.join(output_dir, "mrs")

    if not os.path.isdir(output_dir):
        os.makedirs(output_dir, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp_dir:
        for mrs_file in mrs_files:
            print(f"Processing file {mrs_file}")
            command = f"spec2nii {config['manufacturer']} -j --anon -o {tmp_dir} {mrs_file}"
            run_subcommand(command)

        for file in glob(os.path.join(tmp_dir, "*")):
            if file.endswith(".nii.gz"):
                mrs_tmp = file
                json_tmp = file.replace(".nii.gz", ".json")
                custom_entities = get_custom_entities(config, json_tmp)
                session_string = f"ses-{ses}_" if ses else ""
                suffix = "_mrsref" if mrs_tmp.endswith("_ref.nii.gz") else "_svs"

                mrs_fn = f"sub-{sub}_{session_string}{custom_entities}{suffix}.nii.gz"
                json_fn = mrs_fn.replace(".nii.gz", ".json")

                print(f"Writing {mrs_fn} and corresponding json file...")

                shutil.move(mrs_tmp, os.path.join(output_dir, mrs_fn))
                shutil.move(json_tmp, os.path.join(output_dir, json_fn))







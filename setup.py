from setuptools import setup, find_packages

# Function to read the contents of the requirements file
def read_requirements():
    with open('requirements.txt') as req:
        return req.read().splitlines()

setup(
    name='spec2bids',
    version='1.0.0',
    url='https://github.com/arovai/spec2bids',
    author='Antonin Rovai',
    author_email='antonin.rovai@hubruxelles.be',
    description='Facilitate BIDS formatting of MRS data, based on spec2nii',
    python_requires='>=3.11',
    packages=find_packages(),
    install_requires=read_requirements(),
    entry_points={
        'console_scripts': [
            'spec2bids = spec2bids.spec2bids:main',
        ]},
    include_package_data=True,
    package_data={
            'spec2bids': ['data/**'],
        }
)

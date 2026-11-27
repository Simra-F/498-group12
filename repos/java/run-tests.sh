#!/bin/sh
# Compile the sources and the tests, then run every *Test class.
set -e
rm -rf build && mkdir -p build
javac -d build $(find src tests -name '*.java')
java -cp build taskbox.TestRunner
